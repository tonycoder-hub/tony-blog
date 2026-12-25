"""Real loopback HTTP/1.1 ledger server backed by SQLite WAL with atomic idempotency keys."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class LedgerStore:
    """Thread-safe SQLite WAL ledger recording charges and optional idempotency keys."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS charges (
                charge_id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                idempotency_key TEXT,
                created_at_ms INTEGER NOT NULL
            );
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_keys (
                idempotency_key TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                charge_id INTEGER NOT NULL
            );
            """
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def apply_charge(
        self,
        *,
        order_id: str,
        amount: int,
        idempotency_key: Optional[str],
        commit_delay_ms: float = 0.0,
    ) -> Tuple[int, Dict[str, Any]]:
        if commit_delay_ms > 0:
            time.sleep(commit_delay_ms / 1000.0)
        now_ms = int(time.time() * 1000)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                if idempotency_key:
                    row = self._conn.execute(
                        "SELECT order_id, amount, charge_id FROM idempotency_keys WHERE idempotency_key = ?",
                        (idempotency_key,),
                    ).fetchone()
                    if row is not None:
                        prev_order, prev_amount, prev_charge_id = row
                        if prev_order != order_id or int(prev_amount) != int(amount):
                            self._conn.execute("ROLLBACK;")
                            return 409, {
                                "status": "conflict",
                                "error": "idempotency_key_payload_mismatch",
                                "idempotency_key": idempotency_key,
                            }
                        self._conn.execute("COMMIT;")
                        return 200, {
                            "status": "replayed",
                            "charge_id": int(prev_charge_id),
                            "order_id": order_id,
                            "amount": int(amount),
                            "idempotency_key": idempotency_key,
                        }

                cur = self._conn.execute(
                    "INSERT INTO charges (order_id, amount, idempotency_key, created_at_ms) VALUES (?, ?, ?, ?)",
                    (order_id, int(amount), idempotency_key, now_ms),
                )
                charge_id = int(cur.lastrowid)
                if idempotency_key:
                    self._conn.execute(
                        "INSERT INTO idempotency_keys (idempotency_key, order_id, amount, charge_id) VALUES (?, ?, ?, ?)",
                        (idempotency_key, order_id, int(amount), charge_id),
                    )
                self._conn.execute("COMMIT;")
                return 200, {
                    "status": "committed",
                    "charge_id": charge_id,
                    "order_id": order_id,
                    "amount": int(amount),
                    "idempotency_key": idempotency_key,
                }
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def query_order(self, order_id: str) -> Dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT charge_id, amount, idempotency_key, created_at_ms FROM charges WHERE order_id = ? ORDER BY charge_id ASC",
                (order_id,),
            ).fetchall()
        charges: List[Dict[str, Any]] = [
            {
                "charge_id": int(r[0]),
                "amount": int(r[1]),
                "idempotency_key": r[2],
                "created_at_ms": int(r[3]),
            }
            for r in rows
        ]
        return {
            "order_id": order_id,
            "count": len(charges),
            "total_amount": sum(c["amount"] for c in charges),
            "charges": charges,
        }


class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class LedgerServer:
    """Real loopback TCP/HTTP server wrapping LedgerStore."""

    def __init__(self, db_path: Path, commit_delay_ms: float = 2.0) -> None:
        self.store = LedgerStore(db_path)
        self.commit_delay_ms = commit_delay_ms
        self._server: Optional[_ReuseThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = 0

    def start(self) -> int:
        store = self.store
        delay_ms = self.commit_delay_ms

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, body: Dict[str, Any]) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(raw)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/v1/charges":
                    qs = urllib.parse.parse_qs(parsed.query)
                    order_id = (qs.get("order_id") or [""])[0].strip()
                    if not order_id:
                        self._send_json(400, {"error": "missing order_id"})
                        return
                    self._send_json(200, store.query_order(order_id))
                    return
                if parsed.path == "/health":
                    self._send_json(200, {"ok": True})
                    return
                self._send_json(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/v1/charge":
                    self._send_json(404, {"error": "not_found"})
                    return
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self._send_json(400, {"error": "invalid_json"})
                    return
                order_id = str(payload.get("order_id") or "").strip()
                amount = int(payload.get("amount") or 0)
                idem = (
                    self.headers.get("Idempotency-Key")
                    or payload.get("idempotency_key")
                    or ""
                ).strip() or None
                if not order_id or amount <= 0:
                    self._send_json(400, {"error": "invalid_order_or_amount"})
                    return
                code, resp = store.apply_charge(
                    order_id=order_id,
                    amount=amount,
                    idempotency_key=idem,
                    commit_delay_ms=delay_ms,
                )
                self._send_json(code, resp)

        self._server = _ReuseThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self.store.close()
