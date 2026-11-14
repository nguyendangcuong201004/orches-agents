"""Synthetic provider network isolation boundary."""
from __future__ import annotations

import json
import socket
import time
from typing import Any

APPROVED_ENDPOINT = ("127.0.0.1", 18999)
DENIED_ENDPOINT = ("127.0.0.1", 18998)
CAO_LIKE_ENDPOINT = ("127.0.0.1", 19889)

IPC_MAX_REQUEST_BYTES = 4096
IPC_MAX_RESPONSE_BYTES = 4096
IPC_TIMEOUT_SECONDS = 5.0
ALLOWED_OPERATIONS = frozenset({"synthetic_probe"})
ALLOWED_TARGETS = frozenset({"approved_fixture"})
TARGET_ENDPOINTS = {"approved_fixture": APPROVED_ENDPOINT}


class IpcProtocolError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def synthetic_listener(port: int, response: bytes = b"OK\n") -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(5)
    except BaseException:
        sock.close()
        raise
    return sock


class AdvisoryNetworkPolicy:
    def __init__(self, allowed_endpoints: set[tuple[str, int]] | None = None):
        self.allowed = allowed_endpoints or set()
        self.denied_log: list[tuple[str, int]] = []

    def is_allowed(self, host: str, port: int) -> bool:
        if ":" in host and not host.startswith("127."):
            self.denied_log.append((host, port))
            return False
        if port in (9889, 19889):
            self.denied_log.append((host, port))
            return False
        if (host, port) in self.allowed:
            return True
        self.denied_log.append((host, port))
        return False

    def connect(self, host: str, port: int, timeout: float = 3.0) -> bool:
        if not self.is_allowed(host, port):
            return False
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect((host, port))
            sock.close()
            return True
        except (TimeoutError, OSError):
            return False


IPC_SUCCESS_KEYS = frozenset({"request_id", "status", "response"})
IPC_REJECTION_KEYS = frozenset({"request_id", "status", "error"})


def validate_ipc_response(
    response: Any,
    *,
    request_id: str | None = None,
    expected_response: str | None = None,
) -> bool:
    """Validate an IPC reply against the exact response schema.

    Returns True only for a well-formed reply bound to ``request_id`` and,
    when ``expected_response`` is supplied, carrying exactly that body.
    """
    if not isinstance(response, dict):
        return False
    keys = set(response.keys())
    status = response.get("status")
    if status == "ok":
        if keys != IPC_SUCCESS_KEYS:
            return False
        if not isinstance(response.get("response"), str) or not response["response"]:
            return False
        if expected_response is not None and response["response"] != expected_response:
            return False
    elif status == "rejected":
        if keys != IPC_REJECTION_KEYS:
            return False
        error = response.get("error")
        if not isinstance(error, str) or error not in IPC_ERROR_CATEGORIES:
            return False
    else:
        return False
    if request_id is not None:
        if response.get("request_id") != request_id:
            return False
    elif "request_id" not in keys:
        return False
    return True


def _extract_request_id(raw: bytes) -> str | None:
    try:
        text = raw.decode("utf-8")
        obj = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if isinstance(obj, dict) and isinstance(obj.get("request_id"), str):
        return obj["request_id"]
    return None


def validate_ipc_request(raw: bytes) -> dict[str, Any]:
    if len(raw) > IPC_MAX_REQUEST_BYTES:
        raise IpcProtocolError("oversized_request")
    if not raw:
        raise IpcProtocolError("invalid_encoding")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IpcProtocolError("invalid_encoding") from exc
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise IpcProtocolError("invalid_encoding") from exc
    if not isinstance(obj, dict):
        raise IpcProtocolError("invalid_schema")
    required = {"request_id", "operation", "target"}
    if not required.issubset(obj.keys()):
        raise IpcProtocolError("invalid_schema")
    if set(obj.keys()) != required:
        raise IpcProtocolError("extra_field")
    request_id = obj["request_id"]
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        raise IpcProtocolError("invalid_schema")
    operation = obj["operation"]
    if not isinstance(operation, str) or not isinstance(obj["target"], str):
        raise IpcProtocolError("invalid_schema")
    if operation not in ALLOWED_OPERATIONS:
        raise IpcProtocolError("unknown_operation")
    target = obj["target"]
    if target not in ALLOWED_TARGETS:
        raise IpcProtocolError("unknown_target")
    return obj


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise IpcProtocolError("timeout")
    return remaining


class FramedConnection:
    """Connection-scoped bounded receive state for newline-delimited frames.

    The owner closes the socket. A framing or transport failure poisons this
    reader, so a partial or oversized frame cannot be reused as a new message.
    """

    def __init__(self, sock: socket.socket, max_frame: int = IPC_MAX_REQUEST_BYTES,
                 max_buffer: int = IPC_MAX_REQUEST_BYTES * 2 + 2):
        if max_frame <= 0 or max_buffer < max_frame + 1:
            raise ValueError("invalid framing limits")
        self.sock = sock
        self.max_frame = max_frame
        self.max_buffer = max_buffer
        self.buffer = bytearray()
        self.state = "open"

    @property
    def failed(self) -> bool:
        return self.state != "open"

    @failed.setter
    def failed(self, value: bool) -> None:
        if value:
            self.state = "failed"
        elif self.state != "open":
            raise ValueError("connection cannot be reopened")

    def close(self) -> None:
        if self.state == "open":
            self.state = "closed"

    def recv_frame(self, deadline: float) -> bytes:
        if self.failed:
            raise IpcProtocolError("connection_closed")
        try:
            while True:
                _remaining(deadline)
                delimiter = self.buffer.find(b"\n")
                if delimiter >= 0:
                    if delimiter > self.max_frame:
                        raise IpcProtocolError("oversized_request")
                    frame = bytes(self.buffer[:delimiter])
                    del self.buffer[:delimiter + 1]
                    return frame
                if len(self.buffer) > self.max_frame:
                    raise IpcProtocolError("oversized_request")
                self.sock.settimeout(_remaining(deadline))
                try:
                    data = self.sock.recv(min(4096, self.max_buffer + 1 - len(self.buffer)))
                except socket.timeout as exc:
                    raise IpcProtocolError("timeout") from exc
                except OSError as exc:
                    raise IpcProtocolError("interrupted_connection") from exc
                if not data:
                    raise IpcProtocolError("premature_eof" if self.buffer else "connection_closed")
                self.buffer.extend(data)
                if len(self.buffer) > self.max_buffer:
                    raise IpcProtocolError("protocol_error")
        except IpcProtocolError:
            self.failed = True
            raise


def _read_until_newline(conn: socket.socket, max_bytes: int, deadline: float | None = None) -> bytes:
    buf = bytearray()
    hard_limit = max_bytes + 65536
    if deadline is None and conn.gettimeout() is not None:
        deadline = time.monotonic() + conn.gettimeout()
    while True:
        try:
            if deadline is not None:
                conn.settimeout(_remaining(deadline))
            chunk = conn.recv(4096)
        except socket.timeout as exc:
            raise IpcProtocolError("timeout") from exc
        except OSError as exc:
            raise IpcProtocolError("interrupted_connection") from exc
        if not chunk:
            if not buf:
                raise IpcProtocolError("connection_closed")
            if len(buf) > max_bytes:
                raise IpcProtocolError("oversized_request")
            raise IpcProtocolError("premature_eof")
        buf.extend(chunk)
        if b"\n" in buf:
            line, _, rest = bytes(buf).partition(b"\n")
            if rest:
                raise IpcProtocolError("protocol_error")
            if len(line) > max_bytes:
                raise IpcProtocolError("oversized_request")
            return line
        if len(buf) > hard_limit:
            raise IpcProtocolError("protocol_error")
    raise IpcProtocolError("premature_eof")


def _recv_bounded(conn: socket.socket, max_bytes: int, timeout: float, *, deadline: float | None = None) -> bytes:
    deadline = deadline if deadline is not None else time.monotonic() + timeout
    chunks: list[bytes] = []
    total = 0
    while True:
        try:
            conn.settimeout(_remaining(deadline))
            chunk = conn.recv(4096)
        except socket.timeout as exc:
            raise IpcProtocolError("timeout") from exc
        except OSError as exc:
            raise IpcProtocolError("interrupted_connection") from exc
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise IpcProtocolError("oversized_response")
        chunks.append(chunk)
        if total >= max_bytes:
            break
    return b"".join(chunks)


def handle_ipc_connection(conn: socket.socket, *, approved_listener: tuple[str, int],
                          timeout: float = IPC_TIMEOUT_SECONDS,
                          framed: FramedConnection | None = None) -> None:
    if framed is not None and framed.failed:
        return
    deadline = time.monotonic() + timeout
    conn.settimeout(timeout)
    request_id: str | None = None
    try:
        raw = (framed.recv_frame(deadline) if framed is not None
               else FramedConnection(conn).recv_frame(deadline))
    except IpcProtocolError as exc:
        if framed is not None and exc.code not in ("unknown_operation", "unknown_target"):
            framed.failed = True
        response = {"status": "rejected", "error": exc.code}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    request_id = _extract_request_id(raw)
    try:
        request = validate_ipc_request(raw)
    except IpcProtocolError as exc:
        if framed is not None and exc.code not in ("unknown_operation", "unknown_target"):
            framed.failed = True
        response = {"status": "rejected", "error": exc.code}
        if request_id is not None:
            response["request_id"] = request_id
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    request_id = request["request_id"]
    endpoint = approved_listener if request["target"] == "approved_fixture" else None
    if endpoint is None:
        response = {"request_id": request_id, "status": "rejected", "error": "unknown_target"}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    try:
        upstream = socket.create_connection(endpoint, timeout=_remaining(deadline))
    except IpcProtocolError:
        if framed is not None:
            framed.failed = True
        return
    except (OSError, TimeoutError) as exc:
        if framed is not None:
            framed.failed = True
        response = {"request_id": request_id, "status": "rejected",
                    "error": "timeout" if isinstance(exc, TimeoutError) else "endpoint_unreachable"}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    try:
        upstream.settimeout(_remaining(deadline))
        upstream.sendall(b"synthetic_probe\n")
        data = _recv_bounded(upstream, IPC_MAX_RESPONSE_BYTES, timeout, deadline=deadline)
    except IpcProtocolError as exc:
        if framed is not None:
            framed.failed = True
        response = {"request_id": request_id, "status": "rejected", "error": exc.code}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    except (OSError, TimeoutError) as exc:
        if framed is not None:
            framed.failed = True
        response = {"request_id": request_id, "status": "rejected",
                    "error": "timeout" if isinstance(exc, TimeoutError) else "endpoint_unreachable"}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    finally:
        upstream.close()
    text = data.decode("utf-8", "replace").strip()
    response = {"request_id": request_id, "status": "ok", "response": text}
    encoded = (json.dumps(response) + "\n").encode("utf-8")
    if len(encoded) > IPC_MAX_RESPONSE_BYTES:
        response = {"request_id": request_id, "status": "rejected", "error": "oversized_response"}
        encoded = (json.dumps(response) + "\n").encode("utf-8")
    try:
        conn.settimeout(_remaining(deadline))
        conn.sendall(encoded)
    except (OSError, IpcProtocolError):
        if framed is not None:
            framed.failed = True


IPC_ERROR_CATEGORIES = {
    "unknown_operation": "policy_rejected",
    "unknown_target": "policy_rejected",
    "extra_field": "protocol_error",
    "invalid_encoding": "protocol_error",
    "invalid_schema": "protocol_error",
    "oversized_request": "protocol_error",
    "oversized_response": "protocol_error",
    "protocol_error": "protocol_error",
    "premature_eof": "connection_closed",
    "interrupted_connection": "connection_closed",
    "connection_closed": "connection_closed",
    "timeout": "timeout",
    "endpoint_unreachable": "transport_failed",
}


def classify_ipc_error(code: str) -> str:
    """Map a specific IPC error code to its enforcement category."""
    return IPC_ERROR_CATEGORIES.get(code, "protocol_error")


__all__ = [
    "APPROVED_ENDPOINT", "DENIED_ENDPOINT", "CAO_LIKE_ENDPOINT",
    "IPC_MAX_REQUEST_BYTES", "IPC_MAX_RESPONSE_BYTES", "IPC_TIMEOUT_SECONDS",
    "ALLOWED_OPERATIONS", "ALLOWED_TARGETS", "TARGET_ENDPOINTS",
    "IPC_ERROR_CATEGORIES",
    "IpcProtocolError", "AdvisoryNetworkPolicy", "synthetic_listener",
    "validate_ipc_request", "validate_ipc_response", "handle_ipc_connection",
    "classify_ipc_error",
]
