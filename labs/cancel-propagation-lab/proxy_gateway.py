"""Real TCP/HTTP/1.1 Reverse Proxy + API Gateway pipeline for cancellation propagation lab.

Network topology (3 distinct loopback TCP connections per request):
    Client  --TCP-->  ReverseProxy  --TCP-->  ApiGateway  --TCP-->  InferenceServer

Supported server architecture modes:
  1. `non_streaming_buffered`: stream=false buffered response path (FIN unobserved until end).
  2. `proxy_ignore_abort`: SSE streaming, but ReverseProxy ignores client disconnect
     (models Nginx `proxy_ignore_client_abort on`) and keeps draining Gateway -> Inference.
  3. `gateway_detached_ctx`: ReverseProxy closes upstream cleanly, but ApiGateway consumes
     upstream in a detached task (models Go `context.Background()` / uncancelled task).
  4. `e2e_cancel_propagated`: Every hop watches downstream TCP EOF + write errors and
     immediately closes its upstream TCP socket, propagating abort to InferenceServer.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import time
from typing import Literal

from http_wire import (
    FINAL_CHUNK,
    build_http_request_bytes,
    build_http_response_head_bytes,
    configure_tcp_socket,
    encode_chunk,
    iter_http_chunks,
    read_http_request,
    read_http_response_head,
    safe_close_writer,
    watch_reader_disconnect,
)
from inference_mock import InferenceServer


ArchitectureMode = Literal[
    "non_streaming_buffered",
    "proxy_ignore_abort",
    "gateway_detached_ctx",
    "e2e_cancel_propagated",
]


@dataclass
class HopDiagnostics:
    request_id: str
    downstream_disconnect_at: float | None = None
    upstream_closed_at: float | None = None
    chunks_forwarded: int = 0
    chunks_drained_after_disconnect: int = 0


@dataclass
class ClientAttemptResult:
    request_id: str
    attempt_index: int
    started_at: float
    client_close_ts: float
    timed_out: bool
    client_received_tokens: int
    http_status: int | None = None


class ReverseProxy:
    """Real TCP/HTTP/1.1 streaming reverse proxy (Nginx / Envoy equivalent)."""

    def __init__(
        self,
        upstream_host: str,
        upstream_port: int,
        *,
        ignore_client_abort: bool = False,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self.ignore_client_abort = ignore_client_abort
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._all_idle = asyncio.Event()
        self._all_idle.set()
        self.diagnostics: dict[str, HopDiagnostics] = {}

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
        if self._active_tasks:
            for t in list(self._active_tasks):
                t.cancel()
            await asyncio.gather(*list(self._active_tasks), return_exceptions=True)
            self._active_tasks.clear()

    def reset_diagnostics(self) -> None:
        self.diagnostics.clear()

    async def wait_all_idle(self, timeout: float = 15.0) -> None:
        await asyncio.wait_for(self._all_idle.wait(), timeout=timeout)

    def _on_connect(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        self._all_idle.clear()
        task = asyncio.create_task(self._handle(client_reader, client_writer))
        self._active_tasks.add(task)

        def _done(t: asyncio.Task[None]) -> None:
            self._active_tasks.discard(t)
            if not self._active_tasks:
                self._all_idle.set()

        task.add_done_callback(_done)

    async def _handle(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        configure_tcp_socket(client_writer)
        upstream_writer: asyncio.StreamWriter | None = None
        eof_watcher: asyncio.Task[None] | None = None
        relay_task: asyncio.Task[None] | None = None
        diag: HopDiagnostics | None = None

        try:
            req = await read_http_request(client_reader)
            if req is None:
                return

            req_id = _extract_request_id(req.body)
            diag = HopDiagnostics(request_id=req_id)
            self.diagnostics[req_id] = diag

            upstream_reader, upstream_writer = await asyncio.open_connection(
                self.upstream_host, self.upstream_port
            )
            configure_tcp_socket(upstream_writer)

            out_req = build_http_request_bytes(
                req.method,
                req.path,
                f"{self.upstream_host}:{self.upstream_port}",
                req.body,
                extra_headers=req.raw_headers,
            )
            upstream_writer.write(out_req)
            await upstream_writer.drain()

            downstream_dead = asyncio.Event()

            def _on_client_disconnect() -> None:
                if diag is not None and diag.downstream_disconnect_at is None:
                    diag.downstream_disconnect_at = time.monotonic()
                downstream_dead.set()
                if not self.ignore_client_abort:
                    # Immediately close upstream TCP socket so Gateway observes TCP FIN.
                    if upstream_writer is not None and not upstream_writer.is_closing():
                        upstream_writer.close()
                        if diag is not None and diag.upstream_closed_at is None:
                            diag.upstream_closed_at = time.monotonic()
                    if relay_task is not None and not relay_task.done():
                        relay_task.cancel()

            eof_watcher = watch_reader_disconnect(client_reader, _on_client_disconnect)

            async def _relay() -> None:
                assert upstream_writer is not None
                resp_head = await read_http_response_head(upstream_reader)
                is_chunked = (
                    resp_head.headers.get("transfer-encoding", "").lower() == "chunked"
                )
                head_bytes = build_http_response_head_bytes(
                    resp_head.status,
                    resp_head.reason,
                    resp_head.raw_headers,
                )

                client_alive = not downstream_dead.is_set()
                if client_alive:
                    try:
                        client_writer.write(head_bytes)
                        await client_writer.drain()
                    except (ConnectionError, OSError):
                        client_alive = False
                        _on_client_disconnect()
                        if not self.ignore_client_abort:
                            return

                if is_chunked:
                    async for chunk in iter_http_chunks(upstream_reader):
                        if downstream_dead.is_set():
                            client_alive = False
                        if client_alive:
                            try:
                                client_writer.write(encode_chunk(chunk))
                                await client_writer.drain()
                                if diag is not None:
                                    diag.chunks_forwarded += 1
                            except (ConnectionError, OSError):
                                client_alive = False
                                _on_client_disconnect()
                                if not self.ignore_client_abort:
                                    return
                                if diag is not None:
                                    diag.chunks_drained_after_disconnect += 1
                        else:
                            if not self.ignore_client_abort:
                                return
                            # proxy_ignore_client_abort on: keep draining upstream!
                            if diag is not None:
                                diag.chunks_drained_after_disconnect += 1

                    if client_alive and not downstream_dead.is_set():
                        try:
                            client_writer.write(FINAL_CHUNK)
                            await client_writer.drain()
                        except (ConnectionError, OSError):
                            pass
                else:
                    content_length = int(resp_head.headers.get("content-length", "0"))
                    body = (
                        await upstream_reader.readexactly(content_length)
                        if content_length > 0
                        else await upstream_reader.read()
                    )
                    if client_alive and not downstream_dead.is_set():
                        try:
                            client_writer.write(body)
                            await client_writer.drain()
                        except (ConnectionError, OSError):
                            _on_client_disconnect()

            relay_task = asyncio.create_task(_relay())
            try:
                await relay_task
            except asyncio.CancelledError:
                if not downstream_dead.is_set():
                    raise
        except (ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if eof_watcher is not None and not eof_watcher.done():
                eof_watcher.cancel()
                try:
                    await eof_watcher
                except asyncio.CancelledError:
                    pass
            if diag is not None and diag.upstream_closed_at is None:
                diag.upstream_closed_at = time.monotonic()
            await safe_close_writer(upstream_writer)
            await safe_close_writer(client_writer)


class ApiGateway:
    """Real TCP/HTTP/1.1 API gateway (Go net/http or Python FastAPI equivalent)."""

    def __init__(
        self,
        upstream_host: str,
        upstream_port: int,
        *,
        detached_upstream_ctx: bool = False,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self.detached_upstream_ctx = detached_upstream_ctx
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._all_idle = asyncio.Event()
        self._all_idle.set()
        self.diagnostics: dict[str, HopDiagnostics] = {}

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
        if self._active_tasks:
            for t in list(self._active_tasks):
                t.cancel()
            await asyncio.gather(*list(self._active_tasks), return_exceptions=True)
            self._active_tasks.clear()

    def reset_diagnostics(self) -> None:
        self.diagnostics.clear()

    async def wait_all_idle(self, timeout: float = 15.0) -> None:
        await asyncio.wait_for(self._all_idle.wait(), timeout=timeout)

    def _track_task(self, task: asyncio.Task[None]) -> None:
        self._all_idle.clear()
        self._active_tasks.add(task)

        def _done(t: asyncio.Task[None]) -> None:
            self._active_tasks.discard(t)
            if not self._active_tasks:
                self._all_idle.set()

        task.add_done_callback(_done)

    def _on_connect(
        self,
        proxy_reader: asyncio.StreamReader,
        proxy_writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle(proxy_reader, proxy_writer))
        self._track_task(task)

    async def _handle(
        self,
        proxy_reader: asyncio.StreamReader,
        proxy_writer: asyncio.StreamWriter,
    ) -> None:
        configure_tcp_socket(proxy_writer)
        eof_watcher: asyncio.Task[None] | None = None

        try:
            req = await read_http_request(proxy_reader)
            if req is None:
                return

            req_id = _extract_request_id(req.body)
            diag = HopDiagnostics(request_id=req_id)
            self.diagnostics[req_id] = diag

            if self.detached_upstream_ctx:
                eof_watcher = await self._handle_detached_ctx(
                    req, proxy_reader, proxy_writer, diag
                )
            else:
                eof_watcher = await self._handle_propagated_ctx(
                    req, proxy_reader, proxy_writer, diag
                )
        except (ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if eof_watcher is not None and not eof_watcher.done():
                eof_watcher.cancel()
                try:
                    await eof_watcher
                except asyncio.CancelledError:
                    pass
            await safe_close_writer(proxy_writer)

    async def _handle_propagated_ctx(
        self,
        req,
        proxy_reader: asyncio.StreamReader,
        proxy_writer: asyncio.StreamWriter,
        diag: HopDiagnostics,
    ) -> asyncio.Task[None]:
        """Request-scoped context: downstream TCP EOF cancels upstream immediately."""
        upstream_reader, upstream_writer = await asyncio.open_connection(
            self.upstream_host, self.upstream_port
        )
        configure_tcp_socket(upstream_writer)
        downstream_dead = asyncio.Event()
        relay_task: asyncio.Task[None] | None = None

        def _on_downstream_close() -> None:
            if diag.downstream_disconnect_at is None:
                diag.downstream_disconnect_at = time.monotonic()
            downstream_dead.set()
            if not upstream_writer.is_closing():
                upstream_writer.close()
                if diag.upstream_closed_at is None:
                    diag.upstream_closed_at = time.monotonic()
            if relay_task is not None and not relay_task.done():
                relay_task.cancel()

        eof_watcher = watch_reader_disconnect(proxy_reader, _on_downstream_close)

        try:
            out_req = build_http_request_bytes(
                req.method,
                req.path,
                f"{self.upstream_host}:{self.upstream_port}",
                req.body,
                extra_headers=req.raw_headers,
            )
            upstream_writer.write(out_req)
            await upstream_writer.drain()

            async def _relay() -> None:
                resp_head = await read_http_response_head(upstream_reader)
                is_chunked = (
                    resp_head.headers.get("transfer-encoding", "").lower() == "chunked"
                )
                head_bytes = build_http_response_head_bytes(
                    resp_head.status,
                    resp_head.reason,
                    resp_head.raw_headers,
                )
                proxy_writer.write(head_bytes)
                await proxy_writer.drain()

                if is_chunked:
                    async for chunk in iter_http_chunks(upstream_reader):
                        if downstream_dead.is_set():
                            return
                        proxy_writer.write(encode_chunk(chunk))
                        await proxy_writer.drain()
                        diag.chunks_forwarded += 1
                    if not downstream_dead.is_set():
                        proxy_writer.write(FINAL_CHUNK)
                        await proxy_writer.drain()
                else:
                    content_length = int(resp_head.headers.get("content-length", "0"))
                    body = (
                        await upstream_reader.readexactly(content_length)
                        if content_length > 0
                        else await upstream_reader.read()
                    )
                    if not downstream_dead.is_set():
                        proxy_writer.write(body)
                        await proxy_writer.drain()

            relay_task = asyncio.create_task(_relay())
            try:
                await relay_task
            except asyncio.CancelledError:
                if not downstream_dead.is_set():
                    raise
            except (ConnectionError, OSError):
                _on_downstream_close()
        finally:
            if diag.upstream_closed_at is None:
                diag.upstream_closed_at = time.monotonic()
            await safe_close_writer(upstream_writer)

        return eof_watcher

    async def _handle_detached_ctx(
        self,
        req,
        proxy_reader: asyncio.StreamReader,
        proxy_writer: asyncio.StreamWriter,
        diag: HopDiagnostics,
    ) -> asyncio.Task[None]:
        """Detached background upstream task (models Go context.Background() bug)."""
        downstream_dead = asyncio.Event()
        queue: asyncio.Queue[tuple[str, bytes | None]] = asyncio.Queue()

        def _on_downstream_close() -> None:
            if diag.downstream_disconnect_at is None:
                diag.downstream_disconnect_at = time.monotonic()
            downstream_dead.set()

        eof_watcher = watch_reader_disconnect(proxy_reader, _on_downstream_close)

        async def _detached_upstream_worker() -> None:
            upstream_writer: asyncio.StreamWriter | None = None
            try:
                upstream_reader, upstream_writer = await asyncio.open_connection(
                    self.upstream_host, self.upstream_port
                )
                configure_tcp_socket(upstream_writer)
                out_req = build_http_request_bytes(
                    req.method,
                    req.path,
                    f"{self.upstream_host}:{self.upstream_port}",
                    req.body,
                    extra_headers=req.raw_headers,
                )
                upstream_writer.write(out_req)
                await upstream_writer.drain()

                resp_head = await read_http_response_head(upstream_reader)
                is_chunked = (
                    resp_head.headers.get("transfer-encoding", "").lower() == "chunked"
                )
                head_bytes = build_http_response_head_bytes(
                    resp_head.status,
                    resp_head.reason,
                    resp_head.raw_headers,
                )
                if not downstream_dead.is_set():
                    await queue.put(("head", head_bytes))

                if is_chunked:
                    async for chunk in iter_http_chunks(upstream_reader):
                        if downstream_dead.is_set():
                            # Detached context keeps consuming upstream stream to EOF!
                            diag.chunks_drained_after_disconnect += 1
                        else:
                            await queue.put(("chunk", chunk))
                    if not downstream_dead.is_set():
                        await queue.put(("eof_chunked", None))
                else:
                    content_length = int(resp_head.headers.get("content-length", "0"))
                    body = (
                        await upstream_reader.readexactly(content_length)
                        if content_length > 0
                        else await upstream_reader.read()
                    )
                    if not downstream_dead.is_set():
                        await queue.put(("body", body))
                        await queue.put(("eof_plain", None))
            except (ConnectionError, OSError, asyncio.IncompleteReadError):
                if not downstream_dead.is_set():
                    await queue.put(("error", None))
            finally:
                diag.upstream_closed_at = time.monotonic()
                await safe_close_writer(upstream_writer)

        # Tracked only for graceful harness shutdown; intentionally detached from request!
        bg_task = asyncio.create_task(_detached_upstream_worker())
        self._track_task(bg_task)

        while not downstream_dead.is_set():
            get_task = asyncio.create_task(queue.get())
            dead_task = asyncio.create_task(downstream_dead.wait())
            done, pending = await asyncio.wait(
                {get_task, dead_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for p in pending:
                p.cancel()
                try:
                    await p
                except asyncio.CancelledError:
                    pass

            if dead_task in done:
                break

            kind, payload = get_task.result()
            try:
                if kind == "head" and payload is not None:
                    proxy_writer.write(payload)
                    await proxy_writer.drain()
                elif kind == "chunk" and payload is not None:
                    proxy_writer.write(encode_chunk(payload))
                    await proxy_writer.drain()
                    diag.chunks_forwarded += 1
                elif kind == "body" and payload is not None:
                    proxy_writer.write(payload)
                    await proxy_writer.drain()
                elif kind == "eof_chunked":
                    proxy_writer.write(FINAL_CHUNK)
                    await proxy_writer.drain()
                    break
                elif kind in ("eof_plain", "error"):
                    break
            except (ConnectionError, OSError):
                _on_downstream_close()
                break

        return eof_watcher


class PipelineStack:
    """Starts and tears down a real 3-hop loopback TCP stack for a given mode."""

    def __init__(self, mode: ArchitectureMode) -> None:
        self.mode = mode
        self.inference = InferenceServer()
        self.gateway: ApiGateway | None = None
        self.proxy: ReverseProxy | None = None

    async def start(self) -> None:
        await self.inference.start()

        detached_ctx = self.mode == "gateway_detached_ctx"
        ignore_abort = self.mode == "proxy_ignore_abort"

        self.gateway = ApiGateway(
            self.inference.host,
            self.inference.port,
            detached_upstream_ctx=detached_ctx,
        )
        await self.gateway.start()

        self.proxy = ReverseProxy(
            self.gateway.host,
            self.gateway.port,
            ignore_client_abort=ignore_abort,
        )
        await self.proxy.start()

    async def stop(self) -> None:
        if self.proxy is not None:
            await self.proxy.stop()
        if self.gateway is not None:
            await self.gateway.stop()
        await self.inference.stop()

    def reset_metrics(self) -> None:
        self.inference.reset_metrics()
        if self.gateway is not None:
            self.gateway.reset_diagnostics()
        if self.proxy is not None:
            self.proxy.reset_diagnostics()

    async def wait_all_idle(self, timeout: float = 20.0) -> None:
        await self.inference.wait_all_idle(timeout=timeout)
        if self.gateway is not None:
            await self.gateway.wait_all_idle(timeout=timeout)
        if self.proxy is not None:
            await self.proxy.wait_all_idle(timeout=timeout)

    async def __aenter__(self) -> PipelineStack:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.stop()


async def execute_client_attempt(
    proxy_host: str,
    proxy_port: int,
    *,
    request_id: str,
    attempt_index: int,
    stream: bool,
    prefill_ms: float,
    target_tokens: int,
    decode_tok_per_sec: float,
    client_timeout_s: float,
) -> ClientAttemptResult:
    """Execute one real HTTP/1.1 client attempt over TCP with an end-to-end read timeout."""
    started_at = time.monotonic()
    reader, writer = await asyncio.open_connection(proxy_host, proxy_port)
    configure_tcp_socket(writer)

    body = json.dumps(
        {
            "request_id": request_id,
            "stream": stream,
            "prefill_ms": prefill_ms,
            "target_tokens": target_tokens,
            "decode_tok_per_sec": decode_tok_per_sec,
        }
    ).encode("utf-8")
    raw_req = build_http_request_bytes(
        "POST",
        "/v1/chat/completions",
        f"{proxy_host}:{proxy_port}",
        body,
    )

    received_tokens = 0
    http_status: int | None = None
    timed_out = False
    client_close_ts = 0.0

    async def _do_exchange() -> None:
        nonlocal received_tokens, http_status
        writer.write(raw_req)
        await writer.drain()

        head = await read_http_response_head(reader)
        http_status = head.status
        is_chunked = head.headers.get("transfer-encoding", "").lower() == "chunked"

        if is_chunked:
            buf = ""
            async for chunk in iter_http_chunks(reader):
                buf += chunk.decode("utf-8", errors="replace")
                while "\n\n" in buf:
                    event, buf = buf.split("\n\n", 1)
                    for line in event.splitlines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            return
                        try:
                            obj = json.loads(data_str)
                            if "token" in obj:
                                received_tokens += 1
                        except json.JSONDecodeError:
                            pass
        else:
            content_length = int(head.headers.get("content-length", "0"))
            resp_body = (
                await reader.readexactly(content_length)
                if content_length > 0
                else await reader.read()
            )
            obj = json.loads(resp_body.decode("utf-8"))
            received_tokens = int(obj.get("tokens_generated", 0))

    try:
        await asyncio.wait_for(_do_exchange(), timeout=client_timeout_s)
        client_close_ts = time.monotonic()
    except asyncio.TimeoutError:
        timed_out = True
        client_close_ts = time.monotonic()
        # Close TCP socket immediately so peer receives FIN/RST without delay.
        if not writer.is_closing():
            writer.close()
    finally:
        await safe_close_writer(writer)

    return ClientAttemptResult(
        request_id=request_id,
        attempt_index=attempt_index,
        started_at=started_at,
        client_close_ts=client_close_ts,
        timed_out=timed_out,
        client_received_tokens=received_tokens,
        http_status=http_status,
    )


def _extract_request_id(body: bytes) -> str:
    try:
        obj = json.loads(body.decode("utf-8"))
        return str(obj.get("request_id") or f"req-{time.monotonic_ns()}")
    except Exception:
        return f"req-{time.monotonic_ns()}"
