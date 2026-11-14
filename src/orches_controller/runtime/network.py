"""Synthetic provider network isolation boundary."""
from __future__ import annotations

import json
import socket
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
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(5)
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
    if not isinstance(operation, str) or operation not in ALLOWED_OPERATIONS:
        raise IpcProtocolError("unknown_operation")
    target = obj["target"]
    if not isinstance(target, str) or target not in ALLOWED_TARGETS:
        raise IpcProtocolError("unknown_target")
    return obj


def _read_until_newline(conn: socket.socket, max_bytes: int) -> bytes:
    buf = bytearray()
    while True:
        try:
            chunk = conn.recv(min(4096, max_bytes + 1 - len(buf)))
        except socket.timeout as exc:
            raise IpcProtocolError("timeout") from exc
        except OSError as exc:
            raise IpcProtocolError("interrupted_connection") from exc
        if not chunk:
            if not buf:
                raise IpcProtocolError("interrupted_connection")
            break
        buf.extend(chunk)
        if b"\n" in buf:
            line, _, _rest = bytes(buf).partition(b"\n")
            if len(line) > max_bytes:
                raise IpcProtocolError("oversized_request")
            return line
        if len(buf) > max_bytes:
            raise IpcProtocolError("oversized_request")
    if len(buf) > max_bytes:
        raise IpcProtocolError("oversized_request")
    return bytes(buf)


def _recv_bounded(conn: socket.socket, max_bytes: int, timeout: float) -> bytes:
    conn.settimeout(timeout)
    chunks: list[bytes] = []
    total = 0
    while True:
        try:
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


def handle_ipc_connection(conn: socket.socket, *, approved_listener: tuple[str, int], timeout: float = IPC_TIMEOUT_SECONDS) -> None:
    conn.settimeout(timeout)
    request_id: str | None = None
    try:
        raw = _read_until_newline(conn, IPC_MAX_REQUEST_BYTES)
    except IpcProtocolError as exc:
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
        response = {"status": "rejected", "error": exc.code}
        if request_id is not None:
            response["request_id"] = request_id
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    request_id = request["request_id"]
    endpoint = TARGET_ENDPOINTS.get(request["target"])
    if endpoint is None:
        response = {"request_id": request_id, "status": "rejected", "error": "unknown_target"}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    try:
        upstream = socket.create_connection(endpoint, timeout=timeout)
    except (OSError, socket.timeout, TimeoutError):
        response = {"request_id": request_id, "status": "rejected", "error": "endpoint_unreachable"}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    try:
        upstream.settimeout(timeout)
        upstream.sendall(b"synthetic_probe\n")
        data = _recv_bounded(upstream, IPC_MAX_RESPONSE_BYTES, timeout)
    except IpcProtocolError as exc:
        response = {"request_id": request_id, "status": "rejected", "error": exc.code}
        try:
            conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        return
    except (OSError, socket.timeout, TimeoutError):
        response = {"request_id": request_id, "status": "rejected", "error": "endpoint_unreachable"}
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
        conn.sendall(encoded)
    except OSError:
        pass


__all__ = [
    "APPROVED_ENDPOINT", "DENIED_ENDPOINT", "CAO_LIKE_ENDPOINT",
    "IPC_MAX_REQUEST_BYTES", "IPC_MAX_RESPONSE_BYTES", "IPC_TIMEOUT_SECONDS",
    "ALLOWED_OPERATIONS", "ALLOWED_TARGETS", "TARGET_ENDPOINTS",
    "IpcProtocolError", "AdvisoryNetworkPolicy", "synthetic_listener",
    "validate_ipc_request", "handle_ipc_connection",
]
