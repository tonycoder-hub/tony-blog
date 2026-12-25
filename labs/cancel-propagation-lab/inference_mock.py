"""Real TCP/HTTP/1.1 streaming & non-streaming LLM inference server mock.

Tracks exact wall-clock monotonic timestamps for:
- request arrival & KV-slot allocation (`kv_slots_active`, `peak_kv_slots`)
- prefill duration (`prefill_ms`)
- every generated decode token (`token_timestamps`, `tokens_generated`)
- TCP disconnect detection (`client_disconnect_detected_at`, `abort_reason`)
- KV-slot release (`finished_at`, `kv_slot_duration_s`)

Cancellation is driven purely by real TCP socket state (peer FIN/RST or write errors),
never by in-memory flags shared with the client.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import time
from typing import Any

from http_wire import (
    FINAL_CHUNK,
    build_http_response_head_bytes,
    configure_tcp_socket,
    encode_chunk,
    read_http_request,
    safe_close_writer,
    watch_reader_disconnect,
)


@dataclass
class InferenceRecord:
    request_id: str
    stream: bool
    prefill_ms: float
    target_tokens: int
    decode_tok_per_sec: float
    accepted_at: float
    prefill_done_at: float | None = None
    tokens_generated: int = 0
    token_timestamps: list[float] = field(default_factory=list)
    client_disconnect_detected_at: float | None = None
    finished_at: float = 0.0
    abort_reason: str = "running"
    kv_slot_duration_s: float = 0.0

    def compute_orphan_metrics(self, client_close_ts: float) -> dict[str, Any]:
        """Compute ground-truth post-disconnect orphan metrics against client_close_ts."""
        pre_close_tokens = sum(1 for ts in self.token_timestamps if ts <= client_close_ts)
        orphan_tokens = sum(1 for ts in self.token_timestamps if ts > client_close_ts)
        remaining_at_close = max(0, self.target_tokens - pre_close_tokens)
        orphan_burn_ratio_pct = (
            (orphan_tokens / remaining_at_close) * 100.0 if remaining_at_close > 0 else 0.0
        )
        abort_latency_ms = max(0.0, (self.finished_at - client_close_ts) * 1000.0)
        disconnect_detect_latency_ms = (
            max(0.0, (self.client_disconnect_detected_at - client_close_ts) * 1000.0)
            if self.client_disconnect_detected_at is not None
            else None
        )
        orphan_kv_slot_seconds = max(0.0, self.finished_at - client_close_ts)
        return {
            "pre_close_tokens": pre_close_tokens,
            "orphan_tokens_after_client_close": orphan_tokens,
            "remaining_tokens_at_close": remaining_at_close,
            "orphan_burn_ratio_pct": orphan_burn_ratio_pct,
            "abort_latency_ms": abort_latency_ms,
            "disconnect_detect_latency_ms": disconnect_detect_latency_ms,
            "orphan_kv_slot_seconds": orphan_kv_slot_seconds,
            "total_kv_slot_seconds": self.kv_slot_duration_s,
        }


class InferenceServer:
    """Asyncio HTTP/1.1 inference server with real KV-slot and disconnect accounting."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None
        self.kv_slots_active: int = 0
        self.peak_kv_slots: int = 0
        self.records: dict[str, InferenceRecord] = {}
        self._active_handlers: set[asyncio.Task[None]] = set()
        self._all_idle = asyncio.Event()
        self._all_idle.set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._on_connect,
            host=self.host,
            port=self.port,
            reuse_address=True,
        )
        sockets = self._server.sockets
        if sockets:
            self.port = sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self._active_handlers:
            for task in list(self._active_handlers):
                task.cancel()
            await asyncio.gather(*list(self._active_handlers), return_exceptions=True)
            self._active_handlers.clear()

    def reset_metrics(self) -> None:
        self.peak_kv_slots = self.kv_slots_active
        self.records.clear()

    async def wait_all_idle(self, timeout: float = 15.0) -> None:
        await asyncio.wait_for(self._all_idle.wait(), timeout=timeout)

    def _on_connect(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._active_handlers.add(task)
        task.add_done_callback(self._active_handlers.discard)

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        configure_tcp_socket(writer)
        kv_acquired = False
        record: InferenceRecord | None = None
        eof_watcher: asyncio.Task[None] | None = None

        try:
            req = await read_http_request(reader)
            if req is None:
                return

            if req.method == "GET" and req.path == "/health":
                body = json.dumps(
                    {
                        "status": "ok",
                        "kv_slots_active": self.kv_slots_active,
                        "peak_kv_slots": self.peak_kv_slots,
                    }
                ).encode("utf-8")
                head = build_http_response_head_bytes(
                    200,
                    "OK",
                    [
                        ("Content-Type", "application/json"),
                        ("Content-Length", str(len(body))),
                        ("Connection", "close"),
                    ],
                )
                writer.write(head + body)
                await writer.drain()
                return

            payload = json.loads(req.body.decode("utf-8")) if req.body else {}
            request_id = str(payload.get("request_id") or f"req-{time.monotonic_ns()}")
            stream = bool(payload.get("stream", True))
            prefill_ms = float(payload.get("prefill_ms", 250.0))
            target_tokens = int(payload.get("target_tokens", 300))
            decode_tok_per_sec = float(payload.get("decode_tok_per_sec", 100.0))

            accepted_at = time.monotonic()
            record = InferenceRecord(
                request_id=request_id,
                stream=stream,
                prefill_ms=prefill_ms,
                target_tokens=target_tokens,
                decode_tok_per_sec=decode_tok_per_sec,
                accepted_at=accepted_at,
            )
            self.records[request_id] = record

            self.kv_slots_active += 1
            kv_acquired = True
            if self.kv_slots_active > self.peak_kv_slots:
                self.peak_kv_slots = self.kv_slots_active
            self._all_idle.clear()

            if stream:
                eof_watcher = await self._run_streaming_generation(reader, writer, record)
            else:
                await self._run_non_streaming_generation(reader, writer, record)

        except asyncio.CancelledError:
            if record is not None and record.abort_reason == "running":
                record.abort_reason = "server_shutdown"
            raise
        except (ConnectionError, OSError):
            if record is not None:
                if record.client_disconnect_detected_at is None:
                    record.client_disconnect_detected_at = time.monotonic()
                if record.abort_reason == "running":
                    record.abort_reason = "client_disconnected_io_error"
        finally:
            if eof_watcher is not None and not eof_watcher.done():
                eof_watcher.cancel()
                try:
                    await eof_watcher
                except asyncio.CancelledError:
                    pass

            if record is not None and record.finished_at == 0.0:
                record.finished_at = time.monotonic()
                record.kv_slot_duration_s = record.finished_at - record.accepted_at

            if kv_acquired:
                self.kv_slots_active -= 1
                if self.kv_slots_active == 0:
                    self._all_idle.set()

            await safe_close_writer(writer)

    async def _run_streaming_generation(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        record: InferenceRecord,
    ) -> asyncio.Task[None]:
        """SSE streaming generation with real TCP EOF disconnect monitoring."""
        disconnect_event = asyncio.Event()

        def _on_disconnect() -> None:
            if record.client_disconnect_detected_at is None:
                record.client_disconnect_detected_at = time.monotonic()
            disconnect_event.set()

        eof_watcher = watch_reader_disconnect(reader, _on_disconnect)

        head = build_http_response_head_bytes(
            200,
            "OK",
            [
                ("Content-Type", "text/event-stream"),
                ("Cache-Control", "no-cache"),
                ("Transfer-Encoding", "chunked"),
                ("Connection", "close"),
            ],
        )
        writer.write(head)
        await writer.drain()

        # Prefill phase: abort promptly if upstream/client disconnects before first token.
        prefill_s = record.prefill_ms / 1000.0
        if prefill_s > 0:
            try:
                await asyncio.wait_for(disconnect_event.wait(), timeout=prefill_s)
                record.abort_reason = "client_disconnected_during_prefill"
                return eof_watcher
            except asyncio.TimeoutError:
                pass
        record.prefill_done_at = time.monotonic()

        # Decode phase: continuous-batching step semantics.
        # Before scheduling token i, check if TCP disconnect has arrived; an already
        # started decode step finishes its current forward-pass slot, then evicts.
        decode_start = time.monotonic()
        token_interval = 1.0 / record.decode_tok_per_sec

        for idx in range(1, record.target_tokens + 1):
            if disconnect_event.is_set() or writer.is_closing():
                if record.client_disconnect_detected_at is None:
                    record.client_disconnect_detected_at = time.monotonic()
                record.abort_reason = "client_disconnected_during_decode"
                return eof_watcher

            target_t = decode_start + idx * token_interval
            sleep_for = target_t - time.monotonic()
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)

            tok_ts = time.monotonic()
            record.token_timestamps.append(tok_ts)
            record.tokens_generated += 1

            # If disconnect arrived during this forward step, abort before scheduling next
            # (and skip further streaming writes).
            if disconnect_event.is_set() or writer.is_closing():
                if record.client_disconnect_detected_at is None:
                    record.client_disconnect_detected_at = tok_ts
                record.abort_reason = "client_disconnected_during_decode"
                return eof_watcher

            event_data = (
                f'data: {{"request_id":"{record.request_id}","index":{idx},"token":"t{idx}"}}\n\n'
            ).encode("utf-8")
            try:
                writer.write(encode_chunk(event_data))
                await writer.drain()
            except (ConnectionError, OSError):
                if record.client_disconnect_detected_at is None:
                    record.client_disconnect_detected_at = time.monotonic()
                record.abort_reason = "client_disconnected_during_decode"
                return eof_watcher

        # Completed full target_tokens generation.
        try:
            writer.write(encode_chunk(b"data: [DONE]\n\n") + FINAL_CHUNK)
            await writer.drain()
            record.abort_reason = "completed"
        except (ConnectionError, OSError):
            if record.client_disconnect_detected_at is None:
                record.client_disconnect_detected_at = time.monotonic()
            record.abort_reason = "client_disconnected_on_final_write"

        return eof_watcher

    async def _run_non_streaming_generation(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        record: InferenceRecord,
    ) -> None:
        """Non-streaming stream=false endpoint: buffers full response before writing."""
        prefill_s = record.prefill_ms / 1000.0
        if prefill_s > 0:
            await asyncio.sleep(prefill_s)
        record.prefill_done_at = time.monotonic()

        decode_start = time.monotonic()
        token_interval = 1.0 / record.decode_tok_per_sec
        tokens: list[str] = []

        for idx in range(1, record.target_tokens + 1):
            target_t = decode_start + idx * token_interval
            sleep_for = target_t - time.monotonic()
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
            record.token_timestamps.append(time.monotonic())
            record.tokens_generated += 1
            tokens.append(f"t{idx}")

        body = json.dumps(
            {
                "request_id": record.request_id,
                "tokens_generated": record.tokens_generated,
                "text": " ".join(tokens),
            }
        ).encode("utf-8")
        head = build_http_response_head_bytes(
            200,
            "OK",
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(body))),
                ("Connection", "close"),
            ],
        )

        # In a non-streaming endpoint, peer disconnect is only observable once generation
        # completes and the server finally attempts to write the HTTP response.
        peer_already_closed = reader.at_eof() or writer.is_closing()
        try:
            writer.write(head)
            await writer.drain()
            writer.write(body)
            await writer.drain()
        except (ConnectionError, OSError):
            record.client_disconnect_detected_at = time.monotonic()
            record.abort_reason = "client_disconnected_on_final_write"
            return

        if peer_already_closed or reader.at_eof() or writer.is_closing():
            record.client_disconnect_detected_at = time.monotonic()
            record.abort_reason = "client_disconnected_on_final_write"
        else:
            record.abort_reason = "completed"
