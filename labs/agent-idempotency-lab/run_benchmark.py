#!/usr/bin/env python3
"""Run 3 fault points x 3 strategies x N trials real TCP + SQLite + SIGKILL idempotency benchmark."""

from __future__ import annotations

import argparse
import csv
import json
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fault_proxy import FaultProxy
from ledger_server import LedgerServer
from render_chart import render_svg

HERE = Path(__file__).resolve().parent
WORKER_SCRIPT = HERE / "agent_worker.py"

FAULT_SPECS: List[Tuple[str, str]] = [
    ("F1", "pre_commit_drop"),
    ("F2", "post_commit_drop"),
    ("F3", "post_resp_agent_sigkill"),
]

STRATEGY_SPECS: List[Tuple[str, str]] = [
    ("S1", "naive_retry"),
    ("S2", "per_attempt_uuid"),
    ("S3", "business_key_reconcile"),
]


def _percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _invoke_worker(
    *,
    port: int,
    state_db: Path,
    strategy: str,
    order_id: str,
    amount: int,
    sigkill_before_checkpoint: bool,
) -> Tuple[int, Optional[Dict[str, Any]]]:
    cmd = [
        sys.executable,
        str(WORKER_SCRIPT),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--state-db",
        str(state_db),
        "--strategy",
        strategy,
        "--order-id",
        order_id,
        "--amount",
        str(amount),
        "--max-retries",
        "2",
    ]
    if sigkill_before_checkpoint:
        cmd.append("--sigkill-before-checkpoint")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    parsed: Optional[Dict[str, Any]] = None
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout.strip().splitlines()[-1])
        except ValueError:
            parsed = None
    return proc.returncode, parsed


def run_single_trial(
    *,
    server: LedgerServer,
    proxy: FaultProxy,
    state_db: Path,
    fault_id: str,
    fault_name: str,
    strategy_id: str,
    strategy_name: str,
    trial_idx: int,
    amount: int = 100,
) -> Dict[str, Any]:
    order_id = f"ord-{fault_id}-{strategy_id}-{trial_idx:03d}"
    t0 = time.perf_counter()

    sigkilled = False
    reconciled = False
    wire_errors: List[str] = []

    if fault_name in ("pre_commit_drop", "post_commit_drop"):
        proxy.configure_fault(fault_name)
        rc, out = _invoke_worker(
            port=proxy.port,
            state_db=state_db,
            strategy=strategy_name,
            order_id=order_id,
            amount=amount,
            sigkill_before_checkpoint=False,
        )
        if out:
            reconciled = bool(out.get("reconciled"))
            wire_errors = list(out.get("wire_errors") or [])
        agent_ok = rc == 0 and bool(out and out.get("ok"))
    elif fault_name == "post_resp_agent_sigkill":
        proxy.configure_fault("none")
        # Run 1: worker receives HTTP 200 and gets real SIGKILL before persisting checkpoint.
        rc1, _ = _invoke_worker(
            port=proxy.port,
            state_db=state_db,
            strategy=strategy_name,
            order_id=order_id,
            amount=amount,
            sigkill_before_checkpoint=True,
        )
        sigkilled = rc1 == -signal.SIGKILL
        # Run 2: supervisor restarts fresh worker process to finish pending job.
        rc2, out2 = _invoke_worker(
            port=proxy.port,
            state_db=state_db,
            strategy=strategy_name,
            order_id=order_id,
            amount=amount,
            sigkill_before_checkpoint=False,
        )
        if out2:
            reconciled = bool(out2.get("reconciled"))
            wire_errors = list(out2.get("wire_errors") or [])
        agent_ok = rc2 == 0 and bool(out2 and out2.get("ok"))
    else:
        raise ValueError(f"unknown fault: {fault_name}")

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    truth = server.store.query_order(order_id)
    charge_count = int(truth["count"])
    total_amount = int(truth["total_amount"])
    pstats = proxy.stats()

    # Exact wire-observed HTTP counts (never hardcoded) and strict fault-injection verification.
    post_calls = int(pstats["post_hits"])
    get_calls = int(pstats["get_hits"])
    faults_injected = int(pstats["faults_injected"])
    fault_verified = (
        (faults_injected == 1 and int(pstats["rst_errors"]) == 0)
        if fault_name in ("pre_commit_drop", "post_commit_drop")
        else sigkilled
    )

    return {
        "fault_id": fault_id,
        "fault_name": fault_name,
        "strategy_id": strategy_id,
        "strategy_name": strategy_name,
        "trial": trial_idx,
        "order_id": order_id,
        "expected_amount": amount,
        "actual_charges": charge_count,
        "actual_amount": total_amount,
        "overcharged_units": max(0, total_amount - amount),
        "agent_ok": agent_ok,
        "sigkilled": sigkilled,
        "proxy_faults_injected": faults_injected,
        "fault_verified": fault_verified,
        "valid_trial": bool(fault_verified and agent_ok),
        "wire_error_types": ",".join(wire_errors),
        "http_post_calls": post_calls,
        "http_get_calls": get_calls,
        "reconciled": reconciled,
        "trial_ms": round(elapsed_ms, 2),
    }


def build_summary(rows: List[Dict[str, Any]], *, trials_per_cell: int, amount: int, wall_s: float) -> Dict[str, Any]:
    cells: List[Dict[str, Any]] = []
    by_strategy: Dict[str, Dict[str, Any]] = {}
    invalid_total = sum(1 for r in rows if not r.get("valid_trial"))

    for fid, fname in FAULT_SPECS:
        for sid, sname in STRATEGY_SPECS:
            sub = [r for r in rows if r["fault_id"] == fid and r["strategy_id"] == sid]
            valid = [r for r in sub if r.get("valid_trial")]
            n = len(valid)
            c0 = sum(1 for r in valid if r["actual_charges"] == 0)
            c1 = sum(1 for r in valid if r["actual_charges"] == 1)
            c2 = sum(1 for r in valid if r["actual_charges"] >= 2)
            over = sum(int(r["overcharged_units"]) for r in valid)
            lat = [float(r["trial_ms"]) for r in valid]
            cells.append(
                {
                    "fault_id": fid,
                    "fault_name": fname,
                    "strategy_id": sid,
                    "strategy_name": sname,
                    "trials": len(sub),
                    "valid_trials": n,
                    "invalid_trials": len(sub) - n,
                    "count_zero": c0,
                    "count_once": c1,
                    "count_dup": c2,
                    "missed_rate_pct": round(100.0 * c0 / n, 2) if n else 0.0,
                    "exact_once_rate_pct": round(100.0 * c1 / n, 2) if n else 0.0,
                    "duplicate_rate_pct": round(100.0 * c2 / n, 2) if n else 0.0,
                    "avg_charges": round(sum(r["actual_charges"] for r in valid) / n, 4) if n else 0.0,
                    "max_charges": max((r["actual_charges"] for r in valid), default=0),
                    "overcharged_units": over,
                    "avg_post_calls": round(sum(r["http_post_calls"] for r in valid) / n, 2) if n else 0.0,
                    "avg_get_calls": round(sum(r["http_get_calls"] for r in valid) / n, 2) if n else 0.0,
                    "reconciled_count": sum(1 for r in valid if r["reconciled"]),
                    "sigkilled_count": sum(1 for r in valid if r["sigkilled"]),
                    "trial_ms_p50": round(statistics.median(lat), 2) if lat else 0.0,
                    "trial_ms_p95": round(_percentile(lat, 95.0), 2) if lat else 0.0,
                }
            )

    for sid, sname in STRATEGY_SPECS:
        sub = [r for r in rows if r["strategy_id"] == sid and r.get("valid_trial")]
        n = len(sub)
        dup = sum(1 for r in sub if r["actual_charges"] >= 2)
        once = sum(1 for r in sub if r["actual_charges"] == 1)
        by_strategy[sid] = {
            "strategy_name": sname,
            "trials": n,
            "exact_once_trials": once,
            "duplicate_trials": dup,
            "duplicate_rate_pct": round(100.0 * dup / n, 2) if n else 0.0,
            "overcharged_units": sum(int(r["overcharged_units"]) for r in sub),
        }

    return {
        "config": {
            "trials_per_cell": trials_per_cell,
            "total_trials": len(rows),
            "valid_trials": len(rows) - invalid_total,
            "invalid_trials": invalid_total,
            "amount_per_order": amount,
            "wall_time_s": round(wall_s, 2),
        },
        "cells": cells,
        "totals": {"by_strategy": by_strategy},
    }


def run_benchmark(trials: int = 20, amount: int = 100, output_svg: Path | None = None) -> Dict[str, Any]:
    t_start = time.perf_counter()
    rows: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="agent-idem-lab-") as td:
        tmp = Path(td)
        server = LedgerServer(tmp / "ledger.sqlite", commit_delay_ms=2.0)
        srv_port = server.start()
        proxy = FaultProxy("127.0.0.1", srv_port)
        proxy.start()
        state_db = tmp / "agent_state.sqlite"
        try:
            for fid, fname in FAULT_SPECS:
                for sid, sname in STRATEGY_SPECS:
                    for i in range(1, trials + 1):
                        rows.append(
                            run_single_trial(
                                server=server,
                                proxy=proxy,
                                state_db=state_db,
                                fault_id=fid,
                                fault_name=fname,
                                strategy_id=sid,
                                strategy_name=sname,
                                trial_idx=i,
                                amount=amount,
                            )
                        )
        finally:
            proxy.stop()
            server.stop()

    wall_s = time.perf_counter() - t_start
    summary = build_summary(rows, trials_per_cell=trials, amount=amount, wall_s=wall_s)
    if summary["config"]["invalid_trials"] > 0:
        raise RuntimeError(f"Benchmark had {summary['config']['invalid_trials']} invalid trials; refusing to write summary")

    csv_path = HERE / "results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    summary_path = HERE / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    svg_path = output_svg or (HERE.parents[1] / "public" / "diagrams" / "agent-idempotency-heatmap.svg")
    render_svg(summary, svg_path)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run 3x3 real TCP/SQLite/SIGKILL Agent idempotency benchmark")
    ap.add_argument("--trials", type=int, default=20, help="Trials per (fault, strategy) cell (default 20 -> 180 total)")
    ap.add_argument("--amount", type=int, default=100, help="Virtual units charged per order")
    ap.add_argument("--output-svg", type=Path, default=None)
    args = ap.parse_args()
    summary = run_benchmark(trials=args.trials, amount=args.amount, output_svg=args.output_svg)
    print(json.dumps(summary["totals"], ensure_ascii=False, indent=2))
    print(f"Completed {summary['config']['valid_trials']}/{summary['config']['total_trials']} verified trials in {summary['config']['wall_time_s']}s")


if __name__ == "__main__":
    main()
