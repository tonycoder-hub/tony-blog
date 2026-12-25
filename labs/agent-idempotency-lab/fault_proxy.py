"""Real loopback TCP fault-injection proxy that simulates exact wire-level network drops.

Supports injecting TCP RST (via SO_LINGER) at two distinct moments on the first POST /v1/charge:
  - F1 (pre_commit_drop):  Accepts request bytes, then resets client TCP BEFORE forwarding upstream.
  - F2 (post_commit_drop): Forwards request upstream, verifies a complete HTTP/1.1 200 commit response
                           from LedgerServer, then resets client TCP instead of delivering the response.
  - none / F3:             Passes traffic cleanly (F3 injects a real OS SIGKILL on the Agent worker).
"""

from __future__ import annotations

import socket
import struct
import threading
from typing import Dict, List, Optional, Tuple


def _send_rst_and_close(sock: socket.socket) -> bool:
    rst_ok = False
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        rst_ok = True
    except OSError:
        rst_ok = False
    try:
        sock.close()
    except OSError:
        pass
    return rst_ok


def _read_http_message(sock: socket.socket, timeout: float = 5.0) -> Tuple[bytes, bool]:
    """Read a complete HTTP/1.1 request or response using Content-Length; returns (bytes, complete)."""
    sock.settimeout(timeout)
    buf = bytearray()
    header_end = -1
    while header_end == -1:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf.extend(chunk)
        header_end = buf.find(b"\r\n\r\n")
        if len(buf) > 1024 * 1024:
            break
    if header_end == -1:
        return bytes(buf), False

    headers_raw = buf[:header_end].decode("latin-1", errors="replace")
    content_length = 0
    for line in headers_raw.split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            if k.strip().lower() == "content-length":
                try:
                    content_length = int(v.strip())
                except ValueError:
                    return bytes(buf), False
                break
    body_start = header_end + 4
    while len(buf) - body_start < content_length:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf.extend(chunk)
    complete = (len(buf) - body_start) >= content_length
    return bytes(buf), complete


class FaultProxy:
    """Real loopback TCP proxy injecting deterministic wire faults and observing exact wire counts."""

    def __init__(self, upstream_host: str, upstream_port: int) -> None:
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self._lock = threading.Lock()
        self._fault_mode: str = "none"
        self._post_hits: int = 0
        self._get_hits: int = 0
        self._faults_injected: int = 0
        self._rst_errors: int = 0
        self._listen_sock: Optional[socket.socket] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._workers: List[threading.Thread] = []
        self.port: int = 0

    def configure_fault(self, fault_mode: str) -> None:
        with self._lock:
            self._fault_mode = fault_mode
            self._post_hits = 0
            self._get_hits = 0
            self._faults_injected = 0
            self._rst_errors = 0

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "post_hits": self._post_hits,
                "get_hits": self._get_hits,
                "faults_injected": self._faults_injected,
                "rst_errors": self._rst_errors,
            }

    def start(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        s.listen(64)
        s.settimeout(0.2)
        self._listen_sock = s
        self.port = int(s.getsockname()[1])
        self._stop.clear()
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        self._stop.set()
        if self._listen_sock is not None:
            try:
                self._listen_sock.close()
            except OSError:
                pass
            self._listen_sock = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        with self._lock:
            workers = list(self._workers)
            self._workers.clear()
        for w in workers:
            w.join(timeout=2.0)

    def _accept_loop(self) -> None:
        assert self._listen_sock is not None
        while not self._stop.is_set():
            try:
                client_sock, _ = self._listen_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_client, args=(client_sock,), daemon=True)
            with self._lock:
                self._workers = [w for w in self._workers if w.is_alive()]
                self._workers.append(t)
            t.start()

    def _handle_client(self, client_sock: socket.socket) -> None:
        try:
            client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            req_bytes, req_complete = _read_http_message(client_sock, timeout=5.0)
            if not req_bytes or not req_complete:
                client_sock.close()
                return

            first_line = req_bytes.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
            is_charge_post = first_line.startswith("POST /v1/charge")
            is_charge_get = first_line.startswith("GET /v1/charges")

            inject_mode = "none"
            with self._lock:
                if is_charge_post:
                    self._post_hits += 1
                    if self._post_hits == 1 and self._fault_mode in ("pre_commit_drop", "post_commit_drop"):
                        inject_mode = self._fault_mode
                elif is_charge_get:
                    self._get_hits += 1

            if inject_mode == "pre_commit_drop":
                rst_ok = _send_rst_and_close(client_sock)
                with self._lock:
                    if rst_ok:
                        self._faults_injected += 1
                    else:
                        self._rst_errors += 1
                return

            with socket.create_connection((self.upstream_host, self.upstream_port), timeout=5.0) as up_sock:
                up_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                up_sock.sendall(req_bytes)
                resp_bytes, resp_complete = _read_http_message(up_sock, timeout=5.0)

            if inject_mode == "post_commit_drop":
                status_line = resp_bytes.split(b"\r\n", 1)[0]
                is_200 = resp_complete and status_line.startswith(b"HTTP/1.1 200")
                rst_ok = _send_rst_and_close(client_sock)
                with self._lock:
                    if is_200 and rst_ok:
                        self._faults_injected += 1
                    elif not rst_ok:
                        self._rst_errors += 1
                return

            client_sock.sendall(resp_bytes)
            client_sock.close()
        except OSError:
            _send_rst_and_close(client_sock)
