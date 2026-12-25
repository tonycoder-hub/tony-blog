#!/usr/bin/env python3
"""Standalone Agent worker process executing a side-effecting tool call with crash/retry handling.

Executed as a real OS subprocess so fault F3 (`post_resp_agent_sigkill`) kills this process via
an authentic `SIGKILL` AFTER receiving HTTP 200 from the ledger server and BEFORE persisting the
local Agent completion checkpoint.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


class AgentStateStore:
    """Local Agent state database tracking Write-Ahead Intent, payload fingerprint, and completion."""

    def __init__(self, db_path: Path) -> None:
        self.conn = sqlite3.connect(str(db_path), isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=FULL;")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                order_id TEXT PRIMARY KEY,
                amount INTEGER NOT NULL,
                idempotency_key TEXT,
                state TEXT NOT NULL,
                charge_id INTEGER,
                attempts INTEGER NOT NULL DEFAULT 0,
                updated_at_ms INTEGER NOT NULL
            );
            """
        )

    def close(self) -> None:
        self.conn.close()

    def get_job(self, order_id: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT order_id, amount, idempotency_key, state, charge_id, attempts FROM jobs WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "order_id": row[0],
            "amount": int(row[1]),
            "idempotency_key": row[2],
            "state": row[3],
            "charge_id": row[4],
            "attempts": int(row[5]),
        }

    def record_intent(self, order_id: str, amount: int, idempotency_key: Optional[str]) -> Dict[str, Any]:
        now_ms = int(time.time() * 1000)
        self.conn.execute("BEGIN IMMEDIATE;")
        try:
            existing = self.get_job(order_id)
            if existing is not None:
                self.conn.execute(
                    "UPDATE jobs SET attempts = attempts + 1, updated_at_ms = ? WHERE order_id = ?",
                    (now_ms, order_id),
                )
                self.conn.execute("COMMIT;")
                existing["attempts"] += 1
                return existing
            self.conn.execute(
                "INSERT INTO jobs (order_id, amount, idempotency_key, state, charge_id, attempts, updated_at_ms) "
                "VALUES (?, ?, ?, 'IN_FLIGHT', NULL, 1, ?)",
                (order_id, int(amount), idempotency_key, now_ms),
            )
            self.conn.execute("COMMIT;")
            return {
                "order_id": order_id,
                "amount": int(amount),
                "idempotency_key": idempotency_key,
                "state": "IN_FLIGHT",
                "charge_id": None,
                "attempts": 1,
            }
        except Exception:
            self.conn.execute("ROLLBACK;")
            raise

    def mark_committed(self, order_id: str, amount: int, charge_id: int, idempotency_key: Optional[str]) -> None:
        now_ms = int(time.time() * 1000)
        self.conn.execute(
            """
            INSERT INTO jobs (order_id, amount, idempotency_key, state, charge_id, attempts, updated_at_ms)
            VALUES (?, ?, ?, 'COMMITTED', ?, 1, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                state = 'COMMITTED',
                charge_id = excluded.charge_id,
                idempotency_key = COALESCE(jobs.idempotency_key, excluded.idempotency_key),
                updated_at_ms = excluded.updated_at_ms
            """,
            (order_id, int(amount), idempotency_key, int(charge_id), now_ms),
        )


def _http_post_charge(
    host: str,
    port: int,
    *,
    order_id: str,
    amount: int,
    idempotency_key: Optional[str],
    timeout: float = 3.0,
) -> Tuple[int, Dict[str, Any]]:
    body_dict: Dict[str, Any] = {"order_id": order_id, "amount": int(amount)}
    headers = {"Content-Type": "application/json", "Connection": "close"}
    if idempotency_key:
        body_dict["idempotency_key"] = idempotency_key
        headers["Idempotency-Key"] = idempotency_key
    raw = json.dumps(body_dict).encode("utf-8")
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("POST", "/v1/charge", body=raw, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        return int(resp.status), json.loads(data) if data else {}
    finally:
        conn.close()


def _http_get_charges(host: str, port: int, *, order_id: str, timeout: float = 3.0) -> Tuple[int, Dict[str, Any]]:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", f"/v1/charges?order_id={order_id}", headers={"Connection": "close"})
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        return int(resp.status), json.loads(data) if data else {}
    finally:
        conn.close()


def _verify_reconciled_charges(
    qdata: Dict[str, Any],
    *,
    expected_amount: int,
    expected_key: Optional[str],
) -> Tuple[str, Optional[int]]:
    """Fail-closed reconciliation check: returns ('none' | 'matched' | 'conflict', charge_id)."""
    charges = qdata.get("charges") or []
    count = int(qdata.get("count") or len(charges))
    if count == 0:
        return "none", None
    if count != 1 or len(charges) != 1:
        return "conflict", None
    c = charges[0]
    if int(c.get("amount") or -1) != int(expected_amount):
        return "conflict", None
    if expected_key and c.get("idempotency_key") != expected_key:
        return "conflict", None
    return "matched", int(c["charge_id"])


def run_worker(
    *,
    host: str,
    port: int,
    state_db: Path,
    strategy: str,
    order_id: str,
    amount: int,
    max_retries: int,
    sigkill_before_checkpoint: bool,
) -> Dict[str, Any]:
    store = AgentStateStore(state_db)
    reconciled_from_server = False
    http_post_calls = 0
    http_get_calls = 0
    wire_errors: list[str] = []
    try:
        existing = store.get_job(order_id)
        if existing is not None:
            if int(existing["amount"]) != int(amount):
                return {
                    "ok": False,
                    "strategy": strategy,
                    "order_id": order_id,
                    "state": "CONFLICT",
                    "error": "local_intent_amount_mismatch",
                    "reconciled": False,
                    "http_post_calls": 0,
                    "http_get_calls": 0,
                    "wire_errors": wire_errors,
                }
            if existing["state"] == "COMMITTED":
                return {
                    "ok": True,
                    "strategy": strategy,
                    "order_id": order_id,
                    "state": "COMMITTED",
                    "charge_id": existing["charge_id"],
                    "reconciled": True,
                    "http_post_calls": 0,
                    "http_get_calls": 0,
                    "wire_errors": wire_errors,
                }

        # S3: Write-Ahead Intent Ledger + Deterministic Business Key + Fail-Closed Reconciliation
        durable_key: Optional[str] = None
        if strategy == "business_key_reconcile":
            if existing and existing["state"] == "IN_FLIGHT":
                durable_key = existing["idempotency_key"] or f"charge:{order_id}:v1"
                http_get_calls += 1
                code, qdata = _http_get_charges(host, port, order_id=order_id)
                if code == 200:
                    verdict, cid = _verify_reconciled_charges(
                        qdata, expected_amount=amount, expected_key=durable_key
                    )
                    if verdict == "conflict":
                        return {
                            "ok": False,
                            "strategy": strategy,
                            "order_id": order_id,
                            "state": "CONFLICT",
                            "error": "upstream_reconcile_payload_or_count_mismatch",
                            "reconciled": False,
                            "http_post_calls": http_post_calls,
                            "http_get_calls": http_get_calls,
                            "wire_errors": wire_errors,
                        }
                    if verdict == "matched" and cid is not None:
                        store.mark_committed(order_id, amount, cid, durable_key)
                        reconciled_from_server = True
                        return {
                            "ok": True,
                            "strategy": strategy,
                            "order_id": order_id,
                            "state": "COMMITTED",
                            "charge_id": cid,
                            "reconciled": True,
                            "http_post_calls": http_post_calls,
                            "http_get_calls": http_get_calls,
                            "wire_errors": wire_errors,
                        }
            else:
                durable_key = f"charge:{order_id}:v1"
                store.record_intent(order_id, amount, durable_key)

        last_err = ""
        for _ in range(1, max_retries + 2):
            if strategy == "naive_retry":
                idem_key = None
            elif strategy == "per_attempt_uuid":
                # Anti-pattern: generates a brand-new UUID inside every retry/restart attempt.
                idem_key = f"req-{uuid.uuid4().hex}"
            elif strategy == "business_key_reconcile":
                idem_key = durable_key
            else:
                raise ValueError(f"unknown strategy: {strategy}")

            try:
                http_post_calls += 1
                code, resp = _http_post_charge(
                    host,
                    port,
                    order_id=order_id,
                    amount=amount,
                    idempotency_key=idem_key,
                )
                if code == 409:
                    return {
                        "ok": False,
                        "strategy": strategy,
                        "order_id": order_id,
                        "state": "CONFLICT",
                        "error": str(resp.get("error") or "http_409_conflict"),
                        "reconciled": reconciled_from_server,
                        "http_post_calls": http_post_calls,
                        "http_get_calls": http_get_calls,
                        "wire_errors": wire_errors,
                    }
                if code == 200 and resp.get("charge_id") is not None:
                    if sigkill_before_checkpoint:
                        # Fault F3: Upstream committed & delivered HTTP 200, then OS SIGKILL strikes
                        # right before local Agent checkpoint is persisted!
                        os.kill(os.getpid(), signal.SIGKILL)
                    store.mark_committed(order_id, amount, int(resp["charge_id"]), idem_key)
                    return {
                        "ok": True,
                        "strategy": strategy,
                        "order_id": order_id,
                        "state": "COMMITTED",
                        "charge_id": int(resp["charge_id"]),
                        "reconciled": reconciled_from_server,
                        "http_post_calls": http_post_calls,
                        "http_get_calls": http_get_calls,
                        "wire_errors": wire_errors,
                    }
                last_err = f"http_{code}"
            except (OSError, http.client.HTTPException, ValueError) as exc:
                last_err = f"{type(exc).__name__}:{exc}"
                wire_errors.append(type(exc).__name__)
                if strategy == "business_key_reconcile":
                    try:
                        http_get_calls += 1
                        gcode, qdata = _http_get_charges(host, port, order_id=order_id)
                        if gcode == 200:
                            verdict, cid = _verify_reconciled_charges(
                                qdata, expected_amount=amount, expected_key=durable_key
                            )
                            if verdict == "conflict":
                                return {
                                    "ok": False,
                                    "strategy": strategy,
                                    "order_id": order_id,
                                    "state": "CONFLICT",
                                    "error": "upstream_reconcile_payload_or_count_mismatch",
                                    "reconciled": False,
                                    "http_post_calls": http_post_calls,
                                    "http_get_calls": http_get_calls,
                                    "wire_errors": wire_errors,
                                }
                            if verdict == "matched" and cid is not None:
                                store.mark_committed(order_id, amount, cid, durable_key)
                                return {
                                    "ok": True,
                                    "strategy": strategy,
                                    "order_id": order_id,
                                    "state": "COMMITTED",
                                    "charge_id": cid,
                                    "reconciled": True,
                                    "http_post_calls": http_post_calls,
                                    "http_get_calls": http_get_calls,
                                    "wire_errors": wire_errors,
                                }
                    except (OSError, http.client.HTTPException, ValueError):
                        pass
                time.sleep(0.01)

        return {
            "ok": False,
            "strategy": strategy,
            "order_id": order_id,
            "state": "FAILED",
            "error": last_err,
            "reconciled": reconciled_from_server,
            "http_post_calls": http_post_calls,
            "http_get_calls": http_get_calls,
            "wire_errors": wire_errors,
        }
    finally:
        store.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Standalone Agent charge worker process")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--state-db", type=Path, required=True)
    ap.add_argument("--strategy", choices=("naive_retry", "per_attempt_uuid", "business_key_reconcile"), required=True)
    ap.add_argument("--order-id", required=True)
    ap.add_argument("--amount", type=int, default=100)
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--sigkill-before-checkpoint", action="store_true")
    args = ap.parse_args()

    res = run_worker(
        host=args.host,
        port=args.port,
        state_db=args.state_db,
        strategy=args.strategy,
        order_id=args.order_id,
        amount=args.amount,
        max_retries=args.max_retries,
        sigkill_before_checkpoint=args.sigkill_before_checkpoint,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
