"""Minimal zero-dependency HTTP/1.1 wire framing helpers over asyncio TCP sockets."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import socket
from typing import AsyncIterator, Callable


FINAL_CHUNK = b"0\r\n\r\n"


@dataclass
class HTTPRequest:
    method: str
    path: str
    version: str
    headers: dict[str, str]
    raw_headers: list[tuple[str, str]]
    body: bytes


@dataclass
class HTTPResponseHead:
    version: str
    status: int
    reason: str
    headers: dict[str, str]
    raw_headers: list[tuple[str, str]]


def configure_tcp_socket(writer: asyncio.StreamWriter) -> None:
    """Disable Nagle's algorithm so SSE chunks and FINs flush without delay."""
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass


async def safe_close_writer(writer: asyncio.StreamWriter | None) -> None:
    """Close an asyncio StreamWriter cleanly without hanging on peer teardown."""
    if writer is None:
        return
    try:
        if not writer.is_closing():
            writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
    except Exception:
        pass


async def read_http_request(reader: asyncio.StreamReader) -> HTTPRequest | None:
    """Read a complete HTTP/1.1 request with Content-Length framing."""
    request_line = await reader.readline()
    if not request_line:
        return None
    parts = request_line.decode("latin-1").strip().split(" ", 2)
    if len(parts) != 3:
        raise ValueError(f"Malformed HTTP request line: {request_line!r}")
    method, path, version = parts

    headers: dict[str, str] = {}
    raw_headers: list[tuple[str, str]] = []
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("latin-1").rstrip("\r\n")
        if ":" not in decoded:
            continue
        k, v = decoded.split(":", 1)
        k_strip = k.strip()
        v_strip = v.strip()
        raw_headers.append((k_strip, v_strip))
        headers[k_strip.lower()] = v_strip

    content_length = int(headers.get("content-length", "0"))
    body = b""
    if content_length > 0:
        body = await reader.readexactly(content_length)

    return HTTPRequest(
        method=method,
        path=path,
        version=version,
        headers=headers,
        raw_headers=raw_headers,
        body=body,
    )


def build_http_request_bytes(
    method: str,
    path: str,
    host: str,
    body: bytes,
    extra_headers: list[tuple[str, str]] | None = None,
) -> bytes:
    """Serialize an HTTP/1.1 request with explicit Content-Length and Connection: close."""
    lines = [
        f"{method} {path} HTTP/1.1",
        f"Host: {host}",
        "Content-Type: application/json",
        f"Content-Length: {len(body)}",
        "Connection: close",
    ]
    if extra_headers:
        for k, v in extra_headers:
            if k.lower() in {"host", "content-length", "connection", "content-type"}:
                continue
            lines.append(f"{k}: {v}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    return head + body


async def read_http_response_head(reader: asyncio.StreamReader) -> HTTPResponseHead:
    """Read HTTP/1.1 response status line and headers."""
    status_line = await reader.readline()
    if not status_line:
        raise ConnectionResetError("Upstream closed before sending HTTP status line")
    parts = status_line.decode("latin-1").strip().split(" ", 2)
    if len(parts) < 2:
        raise ValueError(f"Malformed HTTP status line: {status_line!r}")
    version = parts[0]
    status = int(parts[1])
    reason = parts[2] if len(parts) > 2 else ""

    headers: dict[str, str] = {}
    raw_headers: list[tuple[str, str]] = []
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("latin-1").rstrip("\r\n")
        if ":" not in decoded:
            continue
        k, v = decoded.split(":", 1)
        k_strip = k.strip()
        v_strip = v.strip()
        raw_headers.append((k_strip, v_strip))
        headers[k_strip.lower()] = v_strip

    return HTTPResponseHead(
        version=version,
        status=status,
        reason=reason,
        headers=headers,
        raw_headers=raw_headers,
    )


def build_http_response_head_bytes(
    status: int,
    reason: str,
    headers: list[tuple[str, str]],
) -> bytes:
    """Serialize HTTP/1.1 response status line and headers."""
    lines = [f"HTTP/1.1 {status} {reason}"]
    for k, v in headers:
        lines.append(f"{k}: {v}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def encode_chunk(data: bytes) -> bytes:
    """Encode one HTTP/1.1 chunked transfer-encoding frame."""
    return f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n"


async def iter_http_chunks(reader: asyncio.StreamReader) -> AsyncIterator[bytes]:
    """Yield decoded payload bytes from an HTTP/1.1 chunked response body."""
    while True:
        size_line = await reader.readline()
        if not size_line:
            return
        size_str = size_line.decode("ascii").split(";", 1)[0].strip()
        if not size_str:
            continue
        chunk_size = int(size_str, 16)
        if chunk_size == 0:
            # Consume trailing CRLF (and optional trailer headers until blank line).
            while True:
                trailer = await reader.readline()
                if not trailer or trailer in (b"\r\n", b"\n"):
                    break
            return
        payload = await reader.readexactly(chunk_size)
        await reader.readexactly(2)  # Consume chunk-terminating \r\n
        yield payload


def watch_reader_disconnect(
    reader: asyncio.StreamReader,
    on_disconnect: Callable[[], None],
) -> asyncio.Task[None]:
    """Watch a peer TCP socket (after request body read) for EOF (FIN) or RST."""

    async def _watch() -> None:
        try:
            data = await reader.read(1)
            if data == b"":
                on_disconnect()
        except (ConnectionError, OSError):
            on_disconnect()
        except asyncio.CancelledError:
            raise

    return asyncio.create_task(_watch())
