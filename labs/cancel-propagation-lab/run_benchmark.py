#!/usr/bin/env python3
"""Run the 6-scenario LLM Timeout & End-to-End Cancellation Propagation benchmark.

Executes real HTTP/1.1 traffic across 3 loopback TCP hops:
    Client --TCP--> ReverseProxy --TCP--> ApiGateway --TCP--> InferenceServer

Outputs:
    - results.csv   (per-trial raw measurements across all 6 scenarios × N trials)
    - summary.json  (mean, median, P95, burn ratios, KV slots, abort latency, multipliers)
    - ../../public/diagrams/cancel-propagation-waste.svg (publication-grade SVG chart)
"""

from __future__ import annotations

import argparse
import asyncio
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import statistics
import time
from typing import Any

from proxy_gateway import ArchitectureMode, PipelineStack, execute_client_attempt
from render_chart import render_svg


@dataclass(frozen=True)
class ScenarioSpec:
    scenario_id: str
    mode: ArchitectureMode
    name: str
    stream: bool
    attempts: int
    description: str


SCENARIOS: list[ScenarioSpec] = [
    ScenarioSpec(
        scenario_id="S1",
        mode="non_streaming_buffered",
        name="non_streaming_buffered",
        stream=False,
        attempts=1,
        description="Non-streaming stream=false JSON endpoint; disconnect unobserved until full body write.",
    ),
    ScenarioSpec(
        scenario_id="S2",
        mode="proxy_ignore_abort",
        name="proxy_ignore_abort",
        stream=True,
        attempts=1,
        description="SSE streaming enabled, but ReverseProxy ignores client abort (Nginx proxy_ignore_client_abort on).",
    ),
    ScenarioSpec(
        scenario_id="S3",
        mode="gateway_detached_ctx",
        name="gateway_detached_ctx",
        stream=True,
        attempts=1,
        description="ReverseProxy closes cleanly, but ApiGateway drains upstream in detached context (Go context.Background()).",
    ),
    ScenarioSpec(
        scenario_id="S4",
        mode="gateway_detached_ctx",
        name="retry_storm_3x_orphan",
        stream=True,
        attempts=3,
        description="3-attempt timeout+retry storm against S3 (gateway_detached_ctx): 3x concurrent orphan KV slots.",
    ),
    ScenarioSpec(
        scenario_id="S5",
        mode="e2e_cancel_propagated",
        name="e2e_cancel_propagated",
        stream=True,
        attempts=1,
        description="Full E2E TCP FIN propagation: Client -> Proxy -> Gateway -> InferenceEngine immediate abort.",
    ),
    ScenarioSpec(
        scenario_id="S6",
        mode="e2e_cancel_propagated",
        name="e2e_cancel_with_retry",
        stream=True,
        attempts=3,
        description="Same 3-attempt timeout+retry client against S5 (e2e_cancel_propagated): Peak KV slots stays 1.",
    ),
]


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolated percentile matching standard continuous definition."""
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return float(xs[0])
    k = (len(xs) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(xs[int(k)])
    return float(xs[f] + (xs[c] - xs[f]) * (k - f))


async def run_trial(
    stack: PipelineStack,
    spec: ScenarioSpec,
    trial_idx: int,
    *,
    prefill_ms: float,
    target_tokens: int,
    decode_tok_per_sec: float,
    client_timeout_s: float,
    retry_backoff_ms: float,
) -> dict[str, Any]:
    """Execute one full trial (1 or 3 attempts) and wait until all GPU KV slots drain."""
    assert stack.proxy is not None
    stack.reset_metrics()

    trial_start = time.monotonic()
    attempt_results = []

    for attempt_idx in range(1, spec.attempts + 1):
        req_id = f"{spec.scenario_id}-t{trial_idx}-a{attempt_idx}"
        res = await execute_client_attempt(
            stack.proxy.host,
            stack.proxy.port,
            request_id=req_id,
            attempt_index=attempt_idx,
            stream=spec.stream,
            prefill_ms=prefill_ms,
            target_tokens=target_tokens,
            decode_tok_per_sec=decode_tok_per_sec,
            client_timeout_s=client_timeout_s,
        )
        attempt_results.append(res)
        if attempt_idx < spec.attempts and retry_backoff_ms > 0:
            await asyncio.sleep(retry_backoff_ms / 1000.0)

    # Wait until every orphan decode / detached reader finishes cleanly so accounting is exact.
    await stack.wait_all_idle(timeout=30.0)
    trial_wall_s = time.monotonic() - trial_start

    peak_kv_slots = stack.inference.peak_kv_slots
    total_generated = 0
    total_pre_close = 0
    total_delivered = 0
    total_undelivered_pre = 0
    total_orphan = 0
    total_remaining_at_close = 0
    total_kv_slot_s = 0.0
    total_orphan_kv_slot_s = 0.0
    abort_latencies_ms: list[float] = []
    detect_latencies_ms: list[float] = []
    abort_reasons: list[str] = []

    for att in attempt_results:
        rec = stack.inference.records[att.request_id]
        om = rec.compute_orphan_metrics(att.client_close_ts)

        pre_close = om["pre_close_tokens"]
        orphan = om["orphan_tokens_after_client_close"]
        delivered = min(att.client_received_tokens, pre_close)
        undelivered_pre = max(0, pre_close - delivered)

        assert pre_close + orphan == rec.tokens_generated, (
            f"Token accounting mismatch for {att.request_id}: "
            f"{pre_close} + {orphan} != {rec.tokens_generated}"
        )

        total_generated += rec.tokens_generated
        total_pre_close += pre_close
        total_delivered += delivered
        total_undelivered_pre += undelivered_pre
        total_orphan += orphan
        total_remaining_at_close += om["remaining_tokens_at_close"]
        total_kv_slot_s += om["total_kv_slot_seconds"]
        total_orphan_kv_slot_s += om["orphan_kv_slot_seconds"]
        abort_latencies_ms.append(om["abort_latency_ms"])
        if om["disconnect_detect_latency_ms"] is not None:
            detect_latencies_ms.append(om["disconnect_detect_latency_ms"])
        abort_reasons.append(rec.abort_reason)

    orphan_burn_ratio_pct = (
        (total_orphan / total_remaining_at_close) * 100.0
        if total_remaining_at_close > 0
        else 0.0
    )
    orphan_share_of_total_pct = (
        (total_orphan / total_generated) * 100.0 if total_generated > 0 else 0.0
    )

    return {
        "scenario_id": spec.scenario_id,
        "scenario_name": spec.name,
        "architecture_mode": spec.mode,
        "trial": trial_idx,
        "attempts": spec.attempts,
        "stream": int(spec.stream),
        "tokens_generated_total": total_generated,
        "pre_close_tokens": total_pre_close,
        "delivered_before_timeout": total_delivered,
        "undelivered_pre_timeout": total_undelivered_pre,
        "orphan_tokens": total_orphan,
        "remaining_tokens_at_close": total_remaining_at_close,
        "orphan_burn_ratio_pct": round(orphan_burn_ratio_pct, 2),
        "orphan_share_of_total_pct": round(orphan_share_of_total_pct, 2),
        "peak_kv_slots": peak_kv_slots,
        "abort_latency_ms_mean": round(statistics.mean(abort_latencies_ms), 2),
        "abort_latency_ms_max": round(max(abort_latencies_ms), 2),
        "disconnect_detect_latency_ms_mean": (
            round(statistics.mean(detect_latencies_ms), 2) if detect_latencies_ms else None
        ),
        "total_kv_slot_seconds": round(total_kv_slot_s, 4),
        "orphan_kv_slot_seconds": round(total_orphan_kv_slot_s, 4),
        "trial_wall_time_s": round(trial_wall_s, 4),
        "abort_reasons": ";".join(abort_reasons),
    }


def build_summary(
    rows: list[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Aggregate per-trial rows into summary.json with exact stats and multipliers."""
    by_sid: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_sid.setdefault(r["scenario_id"], []).append(r)

    scenario_summaries: list[dict[str, Any]] = []
    for spec in SCENARIOS:
        srows = by_sid.get(spec.scenario_id, [])
        if not srows:
            continue

        gen_vals = [float(r["tokens_generated_total"]) for r in srows]
        pre_vals = [float(r["pre_close_tokens"]) for r in srows]
        deliv_vals = [float(r["delivered_before_timeout"]) for r in srows]
        undeliv_vals = [float(r["undelivered_pre_timeout"]) for r in srows]
        orph_vals = [float(r["orphan_tokens"]) for r in srows]
        burn_vals = [float(r["orphan_burn_ratio_pct"]) for r in srows]
        share_vals = [float(r["orphan_share_of_total_pct"]) for r in srows]
        kv_peaks = [int(r["peak_kv_slots"]) for r in srows]
        abort_vals = [float(r["abort_latency_ms_mean"]) for r in srows]
        detect_vals = [
            float(r["disconnect_detect_latency_ms_mean"])
            for r in srows
            if r["disconnect_detect_latency_ms_mean"] is not None
        ]
        tot_kv_s = [float(r["total_kv_slot_seconds"]) for r in srows]
        orph_kv_s = [float(r["orphan_kv_slot_seconds"]) for r in srows]

        scenario_summaries.append(
            {
                "scenario_id": spec.scenario_id,
                "name": spec.name,
                "mode": spec.mode,
                "description": spec.description,
                "stream": spec.stream,
                "attempts_per_trial": spec.attempts,
                "trials": len(srows),
                "tokens_generated_mean": round(statistics.mean(gen_vals), 2),
                "tokens_generated_median": round(statistics.median(gen_vals), 2),
                "tokens_generated_p95": round(percentile(gen_vals, 95), 2),
                "pre_close_tokens_mean": round(statistics.mean(pre_vals), 2),
                "delivered_before_timeout_mean": round(statistics.mean(deliv_vals), 2),
                "undelivered_pre_timeout_mean": round(statistics.mean(undeliv_vals), 2),
                "orphan_tokens_mean": round(statistics.mean(orph_vals), 2),
                "orphan_tokens_median": round(statistics.median(orph_vals), 2),
                "orphan_tokens_p95": round(percentile(orph_vals, 95), 2),
                "orphan_tokens_min": int(min(orph_vals)),
                "orphan_tokens_max": int(max(orph_vals)),
                "orphan_burn_ratio_pct_mean": round(statistics.mean(burn_vals), 2),
                "orphan_share_of_total_pct_mean": round(statistics.mean(share_vals), 2),
                "peak_kv_slots_mean": round(statistics.mean(kv_peaks), 2),
                "peak_kv_slots_max": max(kv_peaks),
                "abort_latency_ms_mean": round(statistics.mean(abort_vals), 2),
                "abort_latency_ms_median": round(statistics.median(abort_vals), 2),
                "abort_latency_ms_p95": round(percentile(abort_vals, 95), 2),
                "disconnect_detect_latency_ms_mean": (
                    round(statistics.mean(detect_vals), 2) if detect_vals else None
                ),
                "total_kv_slot_seconds_mean": round(statistics.mean(tot_kv_s), 4),
                "orphan_kv_slot_seconds_mean": round(statistics.mean(orph_kv_s), 4),
            }
        )

    # Compute amplification multipliers against ideal S5 baseline.
    by_id_summary = {s["scenario_id"]: s for s in scenario_summaries}
    s5 = by_id_summary["S5"]
    s3 = by_id_summary["S3"]
    s4 = by_id_summary["S4"]
    s6 = by_id_summary["S6"]

    s5_total_tok = max(s5["tokens_generated_mean"], 1e-6)
    s5_kv_s = max(s5["total_kv_slot_seconds_mean"], 1e-6)
    s3_orph = max(s3["orphan_tokens_mean"], 1e-6)

    for s in scenario_summaries:
        s["total_tokens_amplification_vs_s5"] = round(
            s["tokens_generated_mean"] / s5_total_tok, 2
        )
        s["kv_slot_seconds_amplification_vs_s5"] = round(
            s["total_kv_slot_seconds_mean"] / s5_kv_s, 2
        )
        s["orphan_tokens_vs_s3_multiplier"] = round(
            s["orphan_tokens_mean"] / s3_orph, 2
        )

    comparisons = {
        "s5_vs_s3_orphan_tokens_reduction_pct": round(
            (1.0 - s5["orphan_tokens_mean"] / max(s3["orphan_tokens_mean"], 1e-6)) * 100.0, 2
        ),
        "s5_vs_s3_total_tokens_reduction_pct": round(
            (1.0 - s5["tokens_generated_mean"] / max(s3["tokens_generated_mean"], 1e-6)) * 100.0,
            2,
        ),
        "s4_vs_s3_orphan_amplification_x": round(
            s4["orphan_tokens_mean"] / max(s3["orphan_tokens_mean"], 1e-6), 2
        ),
        "s4_vs_s5_total_tokens_amplification_x": round(
            s4["tokens_generated_mean"] / s5_total_tok, 2
        ),
        "s6_vs_s4_total_tokens_reduction_pct": round(
            (1.0 - s6["tokens_generated_mean"] / max(s4["tokens_generated_mean"], 1e-6)) * 100.0,
            2,
        ),
        "s6_vs_s4_orphan_tokens_reduction_pct": round(
            (1.0 - s6["orphan_tokens_mean"] / max(s4["orphan_tokens_mean"], 1e-6)) * 100.0, 2
        ),
        "s6_vs_s4_kv_slot_seconds_reduction_pct": round(
            (
                1.0
                - s6["total_kv_slot_seconds_mean"]
                / max(s4["total_kv_slot_seconds_mean"], 1e-6)
            )
            * 100.0,
            2,
        ),
        "s6_vs_s4_orphan_kv_slot_seconds_reduction_pct": round(
            (
                1.0
                - s6["orphan_kv_slot_seconds_mean"]
                / max(s4["orphan_kv_slot_seconds_mean"], 1e-6)
            )
            * 100.0,
            2,
        ),
        "s4_peak_kv_slots": s4["peak_kv_slots_max"],
        "s6_peak_kv_slots": s6["peak_kv_slots_max"],
    }

    return {
        "config": config,
        "scenarios": scenario_summaries,
        "comparisons": comparisons,
    }


async def run_all_benchmarks(args: argparse.Namespace) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    bench_start = time.monotonic()

    for spec in SCENARIOS:
        print(
            f"\n[{spec.scenario_id}] {spec.name} "
            f"(mode={spec.mode}, stream={spec.stream}, attempts={spec.attempts}) ..."
        )
        async with PipelineStack(spec.mode) as stack:
            for trial in range(1, args.trials + 1):
                row = await run_trial(
                    stack,
                    spec,
                    trial,
                    prefill_ms=args.prefill_ms,
                    target_tokens=args.target_tokens,
                    decode_tok_per_sec=args.decode_tok_per_sec,
                    client_timeout_s=args.client_timeout_s,
                    retry_backoff_ms=args.retry_backoff_ms,
                )
                rows.append(row)
                print(
                    f"  trial {trial}/{args.trials}: "
                    f"gen={row['tokens_generated_total']:3d} "
                    f"deliv={row['delivered_before_timeout']:3d} "
                    f"orphan={row['orphan_tokens']:3d} ({row['orphan_burn_ratio_pct']:5.1f}% burn) "
                    f"peak_kv={row['peak_kv_slots']} "
                    f"abort={row['abort_latency_ms_mean']:6.1f}ms"
                )

    total_bench_s = round(time.monotonic() - bench_start, 2)
    config = {
        "prefill_ms": args.prefill_ms,
        "target_tokens": args.target_tokens,
        "decode_tok_per_sec": args.decode_tok_per_sec,
        "client_timeout_s": args.client_timeout_s,
        "retry_backoff_ms": args.retry_backoff_ms,
        "trials_per_scenario": args.trials,
        "total_benchmark_wall_time_s": total_bench_s,
    }

    # Write results.csv
    csv_path: Path = args.out_dir / "results.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    # Write summary.json
    summary = build_summary(rows, config)
    summary_path: Path = args.out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Generate SVG chart directly from summary.json
    if args.svg_out is not None:
        render_svg(summary, args.svg_out)

    print(f"\nCompleted {len(rows)} real TCP trials in {total_bench_s:.2f}s.")
    print(f"  CSV:     {csv_path}")
    print(f"  Summary: {summary_path}")
    if args.svg_out is not None:
        print(f"  Chart:   {args.svg_out}")

    _print_summary_table(summary)
    return summary


def _print_summary_table(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 108)
    print(
        f"{'ID':<4} {'Scenario':<25} {'Gen':>6} {'Deliv':>6} {'Orphan':>7} "
        f"{'Burn%':>7} {'PeakKV':>6} {'Abort(ms)':>10} {'KV-s':>7} {'Amp(vs S5)':>10}"
    )
    print("-" * 108)
    for s in summary["scenarios"]:
        print(
            f"{s['scenario_id']:<4} {s['name']:<25} "
            f"{s['tokens_generated_mean']:6.1f} "
            f"{s['delivered_before_timeout_mean']:6.1f} "
            f"{s['orphan_tokens_mean']:7.1f} "
            f"{s['orphan_burn_ratio_pct_mean']:6.1f}% "
            f"{s['peak_kv_slots_max']:5d}x "
            f"{s['abort_latency_ms_mean']:10.1f} "
            f"{s['total_kv_slot_seconds_mean']:7.2f} "
            f"{s['total_tokens_amplification_vs_s5']:9.2f}x"
        )
    print("=" * 108)


def parse_args() -> argparse.Namespace:
    here = Path(__file__).resolve().parent
    default_svg = here.parents[1] / "public" / "diagrams" / "cancel-propagation-waste.svg"
    parser = argparse.ArgumentParser(
        description="Run real loopback TCP LLM timeout & cancellation propagation benchmark."
    )
    parser.add_argument("--trials", type=int, default=5, help="Trials per scenario (default: 5)")
    parser.add_argument("--prefill-ms", type=float, default=250.0, help="Prefill latency in ms (default: 250)")
    parser.add_argument("--target-tokens", type=int, default=300, help="Target decode tokens (default: 300)")
    parser.add_argument(
        "--decode-tok-per-sec",
        type=float,
        default=100.0,
        help="Decode throughput in tok/s (default: 100)",
    )
    parser.add_argument(
        "--client-timeout-s",
        type=float,
        default=1.0,
        help="Client read timeout in seconds (default: 1.0)",
    )
    parser.add_argument(
        "--retry-backoff-ms",
        type=float,
        default=50.0,
        help="Delay between retry attempts in S4/S6 in ms (default: 50)",
    )
    parser.add_argument("--out-dir", type=Path, default=here, help="Directory for results.csv and summary.json")
    parser.add_argument("--svg-out", type=Path, default=default_svg, help="Output path for SVG chart")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    asyncio.run(run_all_benchmarks(args))


if __name__ == "__main__":
    main()
