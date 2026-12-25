"""Automated unittest suite verifying real TCP RST, SQLite WAL idempotency, and OS SIGKILL recovery."""

from __future__ import annotations

import http.client
import json
import signal
import socket
import tempfile
import unittest
from pathlib import Path

from fault_proxy import FaultProxy
from ledger_server import LedgerServer
from render_chart import render_svg
from run_benchmark import FAULT_SPECS, STRATEGY_SPECS, build_summary, run_single_trial


class TestAgentIdempotencyLab(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="test-idem-lab-")
        self.tmp = Path(self._td.name)
        self.server = LedgerServer(self.tmp / "ledger.sqlite", commit_delay_ms=1.0)
        self.srv_port = self.server.start()
        self.proxy = FaultProxy("127.0.0.1", self.srv_port)
        self.proxy_port = self.proxy.start()
        self.state_db = self.tmp / "agent_state.sqlite"

    def tearDown(self) -> None:
        self.proxy.stop()
        self.server.stop()
        self._td.cleanup()

    def test_01_f1_pre_commit_drop_all_strategies_charge_once(self) -> None:
        for sid, sname in STRATEGY_SPECS:
            r = run_single_trial(
                server=self.server,
                proxy=self.proxy,
                state_db=self.state_db,
                fault_id="F1",
                fault_name="pre_commit_drop",
                strategy_id=sid,
                strategy_name=sname,
                trial_idx=1,
            )
            self.assertTrue(r["agent_ok"], r)
            self.assertEqual(r["proxy_faults_injected"], 1, r)
            self.assertEqual(r["actual_charges"], 1, f"{sname} on F1 should commit exactly once: {r}")

    def test_02_f2_post_commit_drop_causes_double_charge_on_s1_and_s2(self) -> None:
        for sid, sname in (("S1", "naive_retry"), ("S2", "per_attempt_uuid")):
            r = run_single_trial(
                server=self.server,
                proxy=self.proxy,
                state_db=self.state_db,
                fault_id="F2",
                fault_name="post_commit_drop",
                strategy_id=sid,
                strategy_name=sname,
                trial_idx=1,
            )
            self.assertTrue(r["agent_ok"], r)
            self.assertEqual(r["proxy_faults_injected"], 1, r)
            self.assertEqual(r["actual_charges"], 2, f"{sname} on F2 MUST double-charge: {r}")
            self.assertEqual(r["overcharged_units"], 100, r)

    def test_03_f2_post_commit_drop_s3_reconciles_to_exact_once(self) -> None:
        r = run_single_trial(
            server=self.server,
            proxy=self.proxy,
            state_db=self.state_db,
            fault_id="F2",
            fault_name="post_commit_drop",
            strategy_id="S3",
            strategy_name="business_key_reconcile",
            trial_idx=1,
        )
        self.assertTrue(r["agent_ok"], r)
        self.assertTrue(r["reconciled"], r)
        self.assertEqual(r["actual_charges"], 1, r)
        self.assertEqual(r["overcharged_units"], 0, r)
        self.assertEqual(r["http_post_calls"], 1, r)
        self.assertGreaterEqual(r["http_get_calls"], 1, r)

    def test_04_f3_real_sigkill_double_charges_s1_and_s2_but_s3_exact_once(self) -> None:
        for sid, sname, expected in (
            ("S1", "naive_retry", 2),
            ("S2", "per_attempt_uuid", 2),
            ("S3", "business_key_reconcile", 1),
        ):
            r = run_single_trial(
                server=self.server,
                proxy=self.proxy,
                state_db=self.state_db,
                fault_id="F3",
                fault_name="post_resp_agent_sigkill",
                strategy_id=sid,
                strategy_name=sname,
                trial_idx=1,
            )
            self.assertTrue(r["sigkilled"], f"{sname} must receive authentic SIGKILL: {r}")
            self.assertTrue(r["agent_ok"], r)
            self.assertEqual(r["actual_charges"], expected, r)
            if sid == "S3":
                self.assertTrue(r["reconciled"], r)
                self.assertEqual(r["http_post_calls"], 1, r)

    def test_05_idempotency_key_payload_mismatch_returns_409(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.srv_port, timeout=3.0)
        try:
            body1 = json.dumps({"order_id": "ord-409", "amount": 100}).encode()
            conn.request("POST", "/v1/charge", body=body1, headers={"Content-Type": "application/json", "Idempotency-Key": "k-fixed"})
            r1 = conn.getresponse()
            self.assertEqual(r1.status, 200)
            r1.read()
        finally:
            conn.close()

        conn2 = http.client.HTTPConnection("127.0.0.1", self.srv_port, timeout=3.0)
        try:
            # Same key, different amount -> MUST fail-closed 409 Conflict
            body2 = json.dumps({"order_id": "ord-409", "amount": 250}).encode()
            conn2.request("POST", "/v1/charge", body=body2, headers={"Content-Type": "application/json", "Idempotency-Key": "k-fixed"})
            r2 = conn2.getresponse()
            self.assertEqual(r2.status, 409)
            r2.read()
        finally:
            conn2.close()

        # Same key, identical payload -> replays 200 without duplicating charge
        conn3 = http.client.HTTPConnection("127.0.0.1", self.srv_port, timeout=3.0)
        try:
            body3 = json.dumps({"order_id": "ord-409", "amount": 100}).encode()
            conn3.request("POST", "/v1/charge", body=body3, headers={"Content-Type": "application/json", "Idempotency-Key": "k-fixed"})
            r3 = conn3.getresponse()
            self.assertEqual(r3.status, 200)
            payload3 = json.loads(r3.read().decode())
            self.assertEqual(payload3["status"], "replayed")
        finally:
            conn3.close()
        self.assertEqual(self.server.store.query_order("ord-409")["count"], 1)

    def test_06_zero_port_leaks_and_svg_smoke(self) -> None:
        rows = []
        for fid, fname in FAULT_SPECS:
            for sid, sname in STRATEGY_SPECS:
                rows.append(
                    run_single_trial(
                        server=self.server,
                        proxy=self.proxy,
                        state_db=self.state_db,
                        fault_id=fid,
                        fault_name=fname,
                        strategy_id=sid,
                        strategy_name=sname,
                        trial_idx=99,
                    )
                )
        summary = build_summary(rows, trials_per_cell=1, amount=100, wall_s=0.5)
        svg_out = self.tmp / "heatmap.svg"
        render_svg(summary, svg_out)
        text = svg_out.read_text(encoding="utf-8")
        self.assertIn("<svg ", text)
        self.assertIn('width="960"', text)
        self.assertIn('height="540"', text)

        # Verify stopping proxy/server releases sockets cleanly
        p_port = self.proxy.port
        s_port = self.server.port
        self.proxy.stop()
        self.server.stop()
        for port in (p_port, s_port):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                self.assertNotEqual(s.connect_ex(("127.0.0.1", port)), 0)

    def test_07_worker_reconcile_rejects_amount_mismatch_fail_closed(self) -> None:
        from agent_worker import run_worker

        # First commit amount=100 directly on server with the deterministic key for ord-mismatch
        code, resp = self.server.store.apply_charge(
            order_id="ord-mismatch",
            amount=100,
            idempotency_key="charge:ord-mismatch:v1",
        )
        self.assertEqual(code, 200)
        self.assertIsNotNone(resp["charge_id"])

        # Seed IN_FLIGHT local intent with amount=100, then invoke worker with mismatched amount=250
        from agent_worker import AgentStateStore
        st = AgentStateStore(self.state_db)
        st.record_intent("ord-mismatch", 100, "charge:ord-mismatch:v1")
        st.close()

        res_local = run_worker(
            host="127.0.0.1",
            port=self.proxy_port,
            state_db=self.state_db,
            strategy="business_key_reconcile",
            order_id="ord-mismatch",
            amount=250,
            max_retries=1,
            sigkill_before_checkpoint=False,
        )
        self.assertFalse(res_local["ok"], res_local)
        self.assertEqual(res_local["state"], "CONFLICT", res_local)

        # Also verify upstream reconcile rejects mismatched amount even when local state matches 250
        st2 = AgentStateStore(self.state_db)
        st2.record_intent("ord-mismatch-up", 250, "charge:ord-mismatch-up:v1")
        st2.close()
        self.server.store.apply_charge(
            order_id="ord-mismatch-up",
            amount=100,
            idempotency_key="charge:ord-mismatch-up:v1",
        )
        res_up = run_worker(
            host="127.0.0.1",
            port=self.proxy_port,
            state_db=self.state_db,
            strategy="business_key_reconcile",
            order_id="ord-mismatch-up",
            amount=250,
            max_retries=1,
            sigkill_before_checkpoint=False,
        )
        self.assertFalse(res_up["ok"], res_up)
        self.assertEqual(res_up["state"], "CONFLICT", res_up)
        self.assertEqual(self.server.store.query_order("ord-mismatch-up")["count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
