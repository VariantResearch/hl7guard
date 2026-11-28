"""MLLP transport: send messages to a receiver and capture them back.

The two halves of live interface testing that a file-only workflow
misses. `send` wraps each message in MLLP framing (VT ... FS CR),
waits for the receiver's ACK, and reports the acknowledgement code
per message. `listen` runs a minimal receiver that stores what
arrives to a file and answers every message with an AA application
accept, so a sender can be exercised without a real engine.

Plain sockets from the standard library. No TLS: MLLP in the field
is usually inside a VPN or a site-to-site tunnel, and this tool does
not pretend otherwise.
"""
from __future__ import annotations

import socket
import threading
from dataclasses import dataclass

from .parser import Message, parse_message, split_messages

VT, FS, CR = b"\x0b", b"\x1c", b"\r"


def frame(payload: bytes) -> bytes:
    return VT + payload + FS + CR


def _read_frame(conn: socket.socket, buf: bytearray) -> bytes | None:
    """Read one MLLP frame from the buffer/socket; None on close."""
    while True:
        start = buf.find(VT)
        if start != -1:
            end = buf.find(FS, start)
            if end != -1:
                payload = bytes(buf[start + 1:end])
                del buf[:end + 1]
                return payload
            if start > 0:
                del buf[:start]
        chunk = conn.recv(65536)
        if not chunk:
            return None
        buf.extend(chunk)


@dataclass
class AckResult:
    control_id: str
    code: str  # MSA-1: AA, AE, AR, or "none" / "timeout" / "error"
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.control_id or '?'}: ACK {self.code}" + (
            f" ({self.detail})" if self.detail else "")


def send_messages(messages: list[Message], host: str, port: int,
                  timeout: float = 10.0) -> list[AckResult]:
    results: list[AckResult] = []
    buf = bytearray()
    with socket.create_connection((host, port), timeout=timeout) as conn:
        conn.settimeout(timeout)
        for msg in messages:
            raw = msg.to_hl7().encode("utf-8")
            try:
                conn.sendall(frame(raw))
                payload = _read_frame(conn, buf)
            except (socket.timeout, OSError) as exc:
                results.append(AckResult(msg.control_id, "error", str(exc)))
                break
            if payload is None:
                results.append(AckResult(msg.control_id, "none",
                                         "connection closed without an ACK"))
                break
            ack = parse_message(payload.decode("utf-8", errors="replace"))
            msa = ack.segment("MSA")
            code = msa.get(1) if msa else "none"
            detail = msa.get(3) if msa else ""
            results.append(AckResult(msg.control_id, code, detail))
    return results


def build_ack(msg: Message) -> Message:
    """Minimal AA acknowledgement for a received message."""
    now = "20260101000000"
    msh_in = msg.segment("MSH")
    if msh_in and msh_in.get(7):
        now = msh_in.get(7)
    ack_raw = (
        f"MSH|^~\\&|HL7GUARD|LOCAL|{msh_in.get(3) if msh_in else ''}|"
        f"{msh_in.get(4) if msh_in else ''}|{now}||ACK|ACK{msg.control_id}|P|2.5\r"
        f"MSA|AA|{msg.control_id}\r"
    )
    return parse_message(ack_raw)


class Listener:
    """Collect messages on a port until `count` arrive or stop() is
    called. Runs in a thread so tests and the GUI can use it too."""

    def __init__(self, port: int, count: int | None = None,
                 host: str = "127.0.0.1"):
        self.port = port
        self.count = count
        self.host = host
        self.messages: list[Message] = []
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: OSError | None = None
        self._thread: threading.Thread | None = None
        self._server: socket.socket | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5.0):
            raise OSError("listener did not start within 5 seconds")
        if self._error is not None:
            raise self._error

    def stop(self) -> None:
        self._stop.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _run(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            self._server = srv
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                srv.bind((self.host, self.port))
                srv.listen(5)
            except OSError as exc:
                self._error = exc
                self._ready.set()
                return
            srv.settimeout(0.5)
            self._ready.set()
            while not self._stop.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    conn.settimeout(2.0)
                    buf = bytearray()
                    while not self._stop.is_set():
                        try:
                            payload = _read_frame(conn, buf)
                        except (socket.timeout, OSError):
                            break
                        if payload is None:
                            break
                        try:
                            msg = parse_message(payload.decode(
                                "utf-8", errors="replace"))
                        except ValueError:
                            # Not an HL7 message (a port probe, a
                            # malformed header): no ACK is owed, so
                            # drop the connection instead of dying.
                            break
                        self.messages.append(msg)
                        ack = build_ack(msg)
                        try:
                            conn.sendall(frame(ack.to_hl7().encode("utf-8")))
                        except OSError:
                            break
                        if self.count is not None and \
                                len(self.messages) >= self.count:
                            self._stop.set()
                            break


def capture_to_file(listener: Listener, out_path: str) -> int:
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        for msg in listener.messages:
            fh.write(msg.to_hl7())
    return len(listener.messages)
