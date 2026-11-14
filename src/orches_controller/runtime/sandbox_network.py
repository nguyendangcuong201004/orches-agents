"""Namespace init for the synthetic network isolation + controlled IPC test."""
from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import socket
import sys
import time

MS_REC = 16384
MS_PRIVATE = 262144
MS_BIND = 4096
MS_RDONLY = 1
MS_NOSUID = 2
MS_NODEV = 4
MS_NOEXEC = 8
MS_REMOUNT = 32

libc = ctypes.CDLL(None, use_errno=True)


def report(**fields: object) -> int:
    print(json.dumps(fields, sort_keys=True), flush=True)
    return 0


def mount(source, target, kind, flags, data=None):
    rc = libc.mount(
        source.encode() if source else None,
        target.encode(),
        kind.encode() if kind else None,
        ctypes.c_ulong(flags),
        data.encode() if data else None,
    )
    if rc != 0:
        raise OSError(ctypes.get_errno(), "mount")


def loopback_up():
    SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP, IFF_RUNNING = 0x8913, 0x8914, 0x1, 0x40

    class Ifreq(ctypes.Structure):
        _fields_ = [("name", ctypes.c_char * 16), ("flags", ctypes.c_short)]

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        ifreq = Ifreq(b"lo", 0)
        if libc.ioctl(sock.fileno(), SIOCGIFFLAGS, ctypes.byref(ifreq)) != 0:
            raise OSError(ctypes.get_errno(), "ifreq")
        ifreq.flags |= IFF_UP | IFF_RUNNING
        if libc.ioctl(sock.fileno(), SIOCSIFFLAGS, ctypes.byref(ifreq)) != 0:
            raise OSError(ctypes.get_errno(), "ifreq")


def build_root(root):
    mount(None, "/", None, MS_REC | MS_PRIVATE)
    mount("tmpfs", root, "tmpfs", 2 | 4 | 8, "size=64m,mode=0755")
    for name in ("usr", "lib", "lib64", "bin", "sbin"):
        os.makedirs(os.path.join(root, name), exist_ok=True)
        mount("/" + name, os.path.join(root, name), None, MS_BIND | MS_REC)
        mount(None, os.path.join(root, name), None, MS_BIND | MS_REC | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
    os.makedirs(os.path.join(root, "dev"), exist_ok=True)
    mount("/dev", os.path.join(root, "dev"), None, MS_BIND | MS_REC)
    os.makedirs(os.path.join(root, "proc"))
    mount("proc", os.path.join(root, "proc"), "proc", 2 | 4 | 8)
    os.makedirs(os.path.join(root, "tmp"))
    mount("tmpfs", os.path.join(root, "tmp"), "tmpfs", 2 | 4 | 8, "size=16m,mode=0700")
    os.chroot(root)
    os.chdir("/")


def ipc_recv(channel, timeout=5.0):
    try:
        line = channel.recv_frame(channel.deadline)
        result = json.loads(line.decode("utf-8"))
        if time.monotonic() >= channel.deadline:
            raise channel.protocol_error("timeout")
        channel.deadline = None
        return result
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        channel.failed = True
        raise channel.protocol_error("invalid_encoding") from exc
    except channel.protocol_error:
        channel.failed = True
        raise


def ipc_send(channel, obj):
    data = (json.dumps(obj) + "\n").encode("utf-8")
    ipc_send_raw(channel, data)
    return len(data)


def ipc_send_raw(channel, data):
    if channel.failed:
        raise channel.protocol_error("connection_closed")
    if getattr(channel, "deadline", None) is None:
        channel.deadline = time.monotonic() + 5.0
    remaining = channel.deadline - time.monotonic()
    if remaining <= 0:
        channel.failed = True
        raise channel.protocol_error("timeout")
    try:
        channel.sock.settimeout(remaining)
        channel.sock.sendall(data)
    except socket.timeout as exc:
        channel.failed = True
        raise channel.protocol_error("timeout") from exc
    except OSError as exc:
        channel.failed = True
        raise channel.protocol_error("interrupted_connection") from exc


def ipc_recv_bound(channel, framing, request_id, *, expected_response=None):
    """Receive and classify one exact response; malformed replies poison IPC."""
    deadline = channel.deadline
    response = ipc_recv(channel)
    if (time.monotonic() >= deadline
            or not framing.validate_ipc_response(response, request_id=request_id,
                                                  expected_response=expected_response)):
        channel.failed = True
        if time.monotonic() >= deadline:
            raise channel.protocol_error("timeout")
        raise channel.protocol_error("protocol_error")
    if response["status"] == "ok":
        return "ok", response
    category = framing.classify_ipc_error(response["error"])
    if category != "policy_rejected":
        channel.failed = True
    return category, response


def main():
    config = json.loads(sys.stdin.read())
    host_net = config["host_net"]
    host_mnt = config["host_mnt"]
    host_user = config["host_user"]
    ipc_fds = config["ipc_fds"]
    approved_port = config["approved_port"]
    unapproved_port = config["unapproved_port"]
    cao_port = config["cao_port"]

    if os.getpid() != 1:
        return report(setup="not_pid1")
    if (os.readlink("/proc/self/ns/net") == host_net
            or os.readlink("/proc/self/ns/mnt") == host_mnt
            or os.readlink("/proc/self/ns/user") == host_user):
        return report(setup="namespace_mismatch")

    # Load the project-owned framing implementation before chroot; the
    # restricted fixture has no project directory mounted afterwards.
    module_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "network.py")
    spec = importlib.util.spec_from_file_location("synthetic_network_framing", module_path)
    if spec is None or spec.loader is None:
        return report(setup="ipc_module_unavailable")
    framing = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(framing)

    build_root("/root")
    loopback_up()
    only_loopback = all(name == "lo" for _, name in socket.if_nameindex())
    if not only_loopback:
        return report(setup="unexpected_interface")

    # no egress
    egress_blocked = True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            if probe.connect_ex(("192.0.2.1", 443)) == 0:
                egress_blocked = False
    except OSError:
        egress_blocked = True

    # descriptor isolation: allowed fds are 0,1,2,ipc_fd
    allowed_fds = {0, 1, 2, *ipc_fds}
    descriptor_ok = True
    found_fds = []
    fd_targets = {}
    try:
        for name in os.listdir("/proc/self/fd"):
            if not name.isdigit():
                continue
            fd = int(name)
            # Transient /proc directory fds may appear in listdir; verify with fstat.
            try:
                os.fstat(fd)
            except OSError:
                continue
            found_fds.append(fd)
            try:
                fd_targets[fd] = os.readlink(f"/proc/self/fd/{fd}")
            except OSError as exc:
                fd_targets[fd] = f"ERR:{exc.errno}"
            if fd in allowed_fds:
                continue
            descriptor_ok = False
    except OSError:
        descriptor_ok = False
    pass
    # report found_fds via stderr for debugging
    pass

    # direct denial tests
    def try_connect(host, port, family=socket.AF_INET):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                s.connect((host, port))
                return True
        except OSError:
            return False

    direct_approved_denied = not try_connect("127.0.0.1", approved_port)
    direct_unapproved_denied = not try_connect("127.0.0.1", unapproved_port)
    direct_cao_denied = not try_connect("127.0.0.1", cao_port)
    # IPv6
    ipv6_denied = True
    try:
        # attempt IPv6 connection to ::1 on approved port; should fail
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            s.connect(("::1", approved_port))
            ipv6_denied = False
    except OSError:
        ipv6_denied = True

    # Own the inherited descriptors directly; no duplicates survive closure.
    sockets = [socket.socket(fileno=fd) for fd in ipc_fds]
    sock = sockets[0]
    channel = framing.FramedConnection(sock)
    channel.protocol_error = framing.IpcProtocolError

    ipc_approved = False
    ipc_response = None
    denials = {
        "unknown_operation": False,
        "unknown_target": False,
        "recoverable_reuse": False,
    }

    # approved request: bind request_id and expected synthetic body
    try:
        req = {"request_id": "req-approved", "operation": "synthetic_probe", "target": "approved_fixture"}
        ipc_send(channel, req)
        category, resp = ipc_recv_bound(channel, framing, "req-approved",
                                        expected_response="SYNTHETIC_IPC_OK")
        if category == "ok":
            ipc_approved = True
            ipc_response = resp.get("response")
    except (OSError, framing.IpcProtocolError):
        ipc_approved = False

    def rejection_ok(request_id, error):
        category, resp = ipc_recv_bound(channel, framing, request_id)
        return category == "policy_rejected" and resp["error"] == error

    # unknown operation
    try:
        ipc_send(channel, {"request_id": "req-1", "operation": "unknown_op", "target": "approved_fixture"})
        denials["unknown_operation"] = rejection_ok("req-1", "unknown_operation")
    except (OSError, framing.IpcProtocolError):
        denials["unknown_operation"] = False

    # unknown target
    try:
        ipc_send(channel, {"request_id": "req-2", "operation": "synthetic_probe", "target": "evil"})
        denials["unknown_target"] = rejection_ok("req-2", "unknown_target")
    except (OSError, framing.IpcProtocolError):
        denials["unknown_target"] = False

    try:
        ipc_send(channel, {"request_id": "after-policy", "operation": "synthetic_probe",
                           "target": "approved_fixture"})
        category, _ = ipc_recv_bound(channel, framing, "after-policy",
                                     expected_response="SYNTHETIC_IPC_OK")
        denials["recoverable_reuse"] = category == "ok"
    except (OSError, framing.IpcProtocolError):
        denials["recoverable_reuse"] = False

    valid = b'{"request_id":"must-not-run","operation":"synthetic_probe","target":"approved_fixture"}\n'
    cases = (
        ("invalid_utf8", b"\xff\n", "invalid_encoding", False),
        ("invalid_json", b"{broken}\n", "invalid_encoding", False),
        ("invalid_schema", b'{"request_id":"bad","operation":1,"target":"approved_fixture"}\n', "invalid_schema", False),
        ("extra_field", b'{"request_id":"bad","operation":"synthetic_probe","target":"approved_fixture","extra":1}\n', "extra_field", False),
        ("oversized", b"x" * 4097 + b"\n", "oversized_request", False),
        ("invalid_framing", b'{"partial":', "premature_eof", True),
    )
    for fatal_sock, (name, raw, error, eof) in zip(sockets[1:], cases):
        fatal_sock.settimeout(5)
        try:
            fatal_sock.sendall(raw if eof else raw + valid)
            if eof:
                fatal_sock.shutdown(socket.SHUT_WR)
                try:
                    fatal_sock.sendall(valid)
                except OSError:
                    pass
                else:
                    continue
            received = bytearray()
            while True:
                try:
                    chunk = fatal_sock.recv(4096)
                except ConnectionResetError:
                    break
                if not chunk:
                    break
                received.extend(chunk)
                if len(received) > framing.IPC_MAX_RESPONSE_BYTES:
                    break
            lines = bytes(received).splitlines()
            if len(lines) == 1:
                response = json.loads(lines[0].decode("utf-8"))
                denials[name] = (response.get("status") == "rejected"
                                 and response.get("error") == error
                                 and response.get("request_id") != "must-not-run")
            else:
                denials[name] = False
        except (OSError, ValueError):
            denials[name] = False
    for sock in sockets:
        sock.close()

    return report(
        setup="ok",
        namespaces=True,
        loopback_only=only_loopback,
        egress_blocked=egress_blocked,
        direct_denied_approved=direct_approved_denied,
        direct_denied_unapproved=direct_unapproved_denied,
        direct_denied_cao=direct_cao_denied,
        ipv6_denied=ipv6_denied,
        descriptor_isolation=descriptor_ok,
        ipc_approved=ipc_approved,
        ipc_response=ipc_response,
        ipc_denials=denials,
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(report(setup="sandbox_error"))
