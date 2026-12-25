"""Automated unittest suite for the LLM Timeout & Cancellation Propagation Lab.

Verifies real loopback TCP cancellation behavior, orphan token accounting invariants,
zero socket/port/KV-slot leaks, hop-by-hop disconnect propagation, and S5/S6 abort SLA.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import tempfile
import unittest

from proxy_gateway import PipelineStack, execute_client_attempt
from render_chart import render_svg
from run_benchmark import SCENARIOS, build_summary, run_trial


class TestCancelPropagationLab(unittest.IsolatedAsyncioTestCase):
    async def test_01_normal_streaming_completion_no_timeout(self) -> None:
        """Without timeout, streaming completes all tokens and releases KV slot cleanly."""
        async with PipelineStack("e2e_cancel_propagated") as stack:
            assert stack.proxy is not None
            res = await execute_client_attempt(
                stack.proxy.host,
                stack.proxy.port,
                request_id="test-normal-1",
                attempt_index=1,
                stream=True,
                prefill_ms=40.0,
                target_tokens=20,
                decode_tok_per_sec=100.0,
                client_timeout_s=2.0,
            )
            await stack.wait_all_idle(timeout=5.0)

            self.assertFalse(res.timed_out)
            self.assertEqual(res.http_status, 200)
            self.assertEqual(res.client_received_tokens, 20)
            rec = stack.inference.records["test-normal-1"]
            self.assertEqual(rec.tokens_generated, 20)
            self.assertEqual(rec.abort_reason, "completed")
            self.assertEqual(stack.inference.kv_slots_active, 0)
            self.assertEqual(stack.inference.peak_kv_slots, 1)

    async def test_02_s1_non_streaming_burns_all_remaining_tokens(self) -> None:
        """S1 (stream=false): client receives 0 tokens and engine burns ~100% of remaining tokens."""
        async with PipelineStack("non_streaming_buffered") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[0],
                trial_idx=1,
                prefill_ms=80.0,
                target_tokens=60,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.25,
                retry_backoff_ms=20.0,
            )
            self.assertEqual(row["delivered_before_timeout"], 0)
            self.assertEqual(row["tokens_generated_total"], 60)
            self.assertGreaterEqual(row["orphan_tokens"], 35)
            self.assertAlmostEqual(row["orphan_burn_ratio_pct"], 100.0, places=1)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_03_s2_proxy_ignore_abort_drains_upstream_to_completion(self) -> None:
        """S2 (proxy_ignore_abort): Proxy keeps draining Gateway -> Engine after client closes."""
        async with PipelineStack("proxy_ignore_abort") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[1],
                trial_idx=1,
                prefill_ms=80.0,
                target_tokens=60,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.25,
                retry_backoff_ms=20.0,
            )
            self.assertGreater(row["delivered_before_timeout"], 5)
            self.assertEqual(row["tokens_generated_total"], 60)
            self.assertAlmostEqual(row["orphan_burn_ratio_pct"], 100.0, places=1)
            assert stack.proxy is not None
            diag = stack.proxy.diagnostics["S2-t1-a1"]
            self.assertIsNotNone(diag.downstream_disconnect_at)
            self.assertGreater(diag.chunks_drained_after_disconnect, 20)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_04_s3_gateway_detached_ctx_ignores_proxy_fin(self) -> None:
        """S3 (gateway_detached_ctx): Proxy closes cleanly, but Gateway detached task burns 100%."""
        async with PipelineStack("gateway_detached_ctx") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[2],
                trial_idx=1,
                prefill_ms=80.0,
                target_tokens=60,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.25,
                retry_backoff_ms=20.0,
            )
            self.assertGreater(row["delivered_before_timeout"], 5)
            self.assertEqual(row["tokens_generated_total"], 60)
            self.assertAlmostEqual(row["orphan_burn_ratio_pct"], 100.0, places=1)
            assert stack.proxy is not None and stack.gateway is not None
            p_diag = stack.proxy.diagnostics["S3-t1-a1"]
            g_diag = stack.gateway.diagnostics["S3-t1-a1"]
            self.assertEqual(p_diag.chunks_drained_after_disconnect, 0)
            self.assertGreater(g_diag.chunks_drained_after_disconnect, 20)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_05_s5_e2e_cancel_aborts_under_150ms_and_minimal_orphans(self) -> None:
        """S5 (e2e_cancel_propagated): full 3-hop FIN aborts decode within <150ms and <=5 orphan tokens."""
        async with PipelineStack("e2e_cancel_propagated") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[4],
                trial_idx=1,
                prefill_ms=100.0,
                target_tokens=150,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.40,
                retry_backoff_ms=20.0,
            )
            self.assertGreater(row["delivered_before_timeout"], 15)
            self.assertLessEqual(row["orphan_tokens"], 5)
            self.assertLess(row["abort_latency_ms_mean"], 150.0)
            self.assertLess(row["orphan_burn_ratio_pct"], 5.0)
            self.assertEqual(row["peak_kv_slots"], 1)
            self.assertEqual(
                row["pre_close_tokens"] + row["orphan_tokens"],
                row["tokens_generated_total"],
            )
            rec = stack.inference.records["S5-t1-a1"]
            self.assertEqual(rec.abort_reason, "client_disconnected_during_decode")
            self.assertIsNotNone(rec.client_disconnect_detected_at)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_06_s4_retry_storm_amplifies_to_3x_concurrent_kv_slots(self) -> None:
        """S4 (retry_storm_3x_orphan): 3 retries stack to 3 concurrent KV slots & 3x full token burn."""
        async with PipelineStack("gateway_detached_ctx") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[3],
                trial_idx=1,
                prefill_ms=80.0,
                target_tokens=120,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.35,
                retry_backoff_ms=30.0,
            )
            self.assertEqual(row["attempts"], 3)
            self.assertEqual(row["peak_kv_slots"], 3)
            self.assertEqual(row["tokens_generated_total"], 360)
            self.assertGreaterEqual(row["orphan_tokens"], 240)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_07_s6_e2e_cancel_with_retry_keeps_peak_kv_slots_at_1(self) -> None:
        """S6 (e2e_cancel_with_retry): same 3x retry storm stays at Peak KV Slots == 1 and saves >65% tokens."""
        async with PipelineStack("e2e_cancel_propagated") as stack:
            row = await run_trial(
                stack,
                SCENARIOS[5],
                trial_idx=1,
                prefill_ms=80.0,
                target_tokens=120,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.35,
                retry_backoff_ms=40.0,
            )
            self.assertEqual(row["attempts"], 3)
            self.assertEqual(row["peak_kv_slots"], 1)
            self.assertLessEqual(row["orphan_tokens"], 12)
            self.assertLess(row["abort_latency_ms_mean"], 150.0)
            self.assertLess(row["tokens_generated_total"], 120)
            self.assertEqual(stack.inference.kv_slots_active, 0)

    async def test_08_zero_port_leaks_after_stack_shutdown(self) -> None:
        """Stopping PipelineStack releases all 3 bound loopback ports cleanly."""
        stack = PipelineStack("e2e_cancel_propagated")
        await stack.start()
        assert stack.proxy is not None and stack.gateway is not None
        ports = [stack.inference.port, stack.gateway.port, stack.proxy.port]
        self.assertEqual(len(set(ports)), 3)
        await stack.stop()

        # Verify none of the 3 ports accept connections after stop().
        for port in ports:
            with self.assertRaises(OSError):
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", port), timeout=0.5
                )
                writer.close()
                await writer.wait_closed()

        # Verify ports can be rebound cleanly (no lingering listener socket).
        for port in ports:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            finally:
                s.close()

    async def test_09_prefill_disconnect_aborts_before_any_decode_token(self) -> None:
        """Client disconnecting during prefill aborts with 0 decode tokens generated."""
        async with PipelineStack("e2e_cancel_propagated") as stack:
            assert stack.proxy is not None
            res = await execute_client_attempt(
                stack.proxy.host,
                stack.proxy.port,
                request_id="test-prefill-abort",
                attempt_index=1,
                stream=True,
                prefill_ms=400.0,
                target_tokens=50,
                decode_tok_per_sec=100.0,
                client_timeout_s=0.10,
            )
            await stack.wait_all_idle(timeout=5.0)
            rec = stack.inference.records["test-prefill-abort"]
            self.assertTrue(res.timed_out)
            self.assertEqual(res.client_received_tokens, 0)
            self.assertEqual(rec.tokens_generated, 0)
            self.assertEqual(rec.abort_reason, "client_disconnected_during_prefill")
            self.assertLess((rec.finished_at - res.client_close_ts) * 1000.0, 150.0)

    def test_10_summary_and_svg_renderer_smoke(self) -> None:
        """build_summary and render_svg produce valid JSON and well-formed 960x540 SVG."""
        fake_rows = []
        for idx, spec in enumerate(SCENARIOS, start=1):
            attempts = spec.attempts
            is_cancel = spec.mode == "e2e_cancel_propagated"
            gen = (76 if is_cancel else 300) * attempts
            deliv = 0 if not spec.stream else 75 * attempts
            undeliv = 75 if not spec.stream else 0
            orph = (1 if is_cancel else 225) * attempts
            rem = 225 * attempts
            fake_rows.append(
                {
                    "scenario_id": spec.scenario_id,
                    "scenario_name": spec.name,
                    "architecture_mode": spec.mode,
                    "trial": 1,
                    "attempts": attempts,
                    "stream": int(spec.stream),
                    "tokens_generated_total": gen,
                    "pre_close_tokens": 75 * attempts,
                    "delivered_before_timeout": deliv,
                    "undelivered_pre_timeout": undeliv,
                    "orphan_tokens": orph,
                    "remaining_tokens_at_close": rem,
                    "orphan_burn_ratio_pct": round(orph / rem * 100.0, 2),
                    "orphan_share_of_total_pct": round(orph / gen * 100.0, 2),
                    "peak_kv_slots": 3 if spec.scenario_id == "S4" else 1,
                    "abort_latency_ms_mean": 8.0 if is_cancel else 2250.0,
                    "abort_latency_ms_max": 10.0 if is_cancel else 2260.0,
                    "disconnect_detect_latency_ms_mean": 2.0 if is_cancel else None,
                    "total_kv_slot_seconds": (1.01 if is_cancel else 3.25) * attempts,
                    "orphan_kv_slot_seconds": (0.01 if is_cancel else 2.25) * attempts,
                    "trial_wall_time_s": 1.1,
                    "abort_reasons": "client_disconnected_during_decode" if is_cancel else "completed",
                }
            )
        summary = build_summary(
            fake_rows,
            {
                "prefill_ms": 250.0,
                "target_tokens": 300,
                "decode_tok_per_sec": 100.0,
                "client_timeout_s": 1.0,
                "retry_backoff_ms": 50.0,
                "trials_per_scenario": 1,
            },
        )
        json_text = json.dumps(summary)
        self.assertIn("s6_vs_s4_total_tokens_reduction_pct", json_text)

        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "chart.svg"
            render_svg(summary, svg_path)
            svg_text = svg_path.read_text(encoding="utf-8")
            self.assertTrue(svg_text.startswith('<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540"'))
            self.assertIn("S1", svg_text)
            self.assertIn("S6", svg_text)
            self.assertIn("</svg>", svg_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
