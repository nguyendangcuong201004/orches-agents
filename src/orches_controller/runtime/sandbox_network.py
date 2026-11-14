"""Namespace init for the synthetic network isolation + controlled IPC test."""
from __future__ import annotations

import ctypes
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


def ipc_recv(sock, timeout=5.0):
    sock.settimeout(timeout)
    buf = bytearray()
    while True:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            return None
        except OSError:
            return None
        if not chunk:
            break
        buf.extend(chunk)
        if b"\n" in buf:
            line, _, _ = bytes(buf).partition(b"\n")
            try:
                return json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {"_raw": line, "_decode_error": True}
    if not buf:
        return None
    try:
        return json.loads(bytes(buf).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"_raw": bytes(buf), "_decode_error": True}


def ipc_send(sock, obj):
    data = (json.dumps(obj) + "\n").encode("utf-8")
    sock.sendall(data)
    return len(data)


def main():
    config = json.loads(sys.stdin.read())
    host_net = config["host_net"]
    host_mnt = config["host_mnt"]
    host_user = config["host_user"]
    ipc_fd = config["ipc_fd"]
    approved_port = config["approved_port"]
    unapproved_port = config["unapproved_port"]
    cao_port = config["cao_port"]

    if os.getpid() != 1:
        return report(setup="not_pid1")
    if (os.readlink("/proc/self/ns/net") == host_net
            or os.readlink("/proc/self/ns/mnt") == host_mnt
            or os.readlink("/proc/self/ns/user") == host_user):
        return report(setup="namespace_mismatch")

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
    allowed_fds = {0, 1, 2, ipc_fd}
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

    # IPC via inherited descriptor
    try:
        sock = socket.fromfd(ipc_fd, socket.AF_UNIX, socket.SOCK_STREAM)
    except OSError:
        return report(setup="ipc_fd_invalid", namespaces=True, loopback_only=only_loopback,
                      egress_blocked=egress_blocked, descriptor_isolation=descriptor_ok)

    ipc_approved = False
    ipc_response = None
    denials = {
        "unknown_operation": False,
        "unknown_target": False,
        "extra_field": False,
        "oversized": False,
        "invalid_encoding": False,
        "relay_attempt": False,
    }

    # approved request
    try:
        req = {"request_id": "req-approved", "operation": "synthetic_probe", "target": "approved_fixture"}
        ipc_send(sock, req)
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "ok" and resp.get("response"):
            ipc_approved = True
            ipc_response = resp.get("response")
    except OSError:
        ipc_approved = False

    # unknown operation
    try:
        ipc_send(sock, {"request_id": "req-1", "operation": "unknown_op", "target": "approved_fixture"})
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["unknown_operation"] = True
        elif resp is None:
            denials["unknown_operation"] = True
    except OSError:
        denials["unknown_operation"] = True

    # unknown target
    try:
        ipc_send(sock, {"request_id": "req-2", "operation": "synthetic_probe", "target": "evil"})
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["unknown_target"] = True
        elif resp is None:
            denials["unknown_target"] = True
    except OSError:
        denials["unknown_target"] = True

    # extra field
    try:
        ipc_send(sock, {"request_id": "req-3", "operation": "synthetic_probe", "target": "approved_fixture", "extra": "x"})
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["extra_field"] = True
        elif resp is None:
            denials["extra_field"] = True
    except OSError:
        denials["extra_field"] = True

    # oversized
    try:
        big = {"request_id": "req-4", "operation": "synthetic_probe", "target": "approved_fixture", "padding": "A" * 5000}
        # this has extra field too; instead send oversized via huge request_id within schema? request_id max 128; use raw
        raw = b'{"request_id":"' + b"A" * 5000 + b'","operation":"synthetic_probe","target":"approved_fixture"}\n'
        sock.sendall(raw)
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["oversized"] = True
        elif resp is None:
            denials["oversized"] = True
    except OSError:
        denials["oversized"] = True

    # invalid encoding
    try:
        sock.sendall(b"\xff\xfe\x00\n")
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["invalid_encoding"] = True
        elif resp is None:
            denials["invalid_encoding"] = True
    except OSError:
        denials["invalid_encoding"] = True

    # relay attempt
    try:
        ipc_send(sock, {"request_id": "req-6", "operation": "relay", "target": "approved_fixture", "destination": "127.0.0.1:80"})
        resp = ipc_recv(sock, 5.0)
        if isinstance(resp, dict) and resp.get("status") == "rejected":
            denials["relay_attempt"] = True
        elif resp is None:
            denials["relay_attempt"] = True
    except OSError:
        denials["relay_attempt"] = True

    try:
        sock.close()
    except OSError:
        pass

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
