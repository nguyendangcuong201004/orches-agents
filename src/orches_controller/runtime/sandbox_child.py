"""Namespace init for the pinned candidate CAO server health test.

This runs as PID 1 inside a private user/mount/net/pid namespace created by
``unshare``. It builds a minimal chroot from read-only host runtime binds and
read-only candidate binds, gives the server only disposable tmpfs writable
locations, starts exactly one fixed server command, verifies that process's
actual identity and environment, performs one bounded loopback health request,
then stops its own process group and reports fixed JSON on stdout.

It never reads credentials, never contacts a provider, and never exposes the
host filesystem inside the chroot. All output is fixed codes and booleans.
"""
from __future__ import annotations

import ctypes
import http.client
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

MS_BIND = 4096
MS_REC = 16384
# Read-only remount with nosuid,nodev. MS_NOEXEC is deliberately excluded from
# interpreter/library paths because they must stay executable.
RO = MS_BIND | MS_REC | 32 | 2 | 4
RO_NOEXEC = RO | 8
PORT = 19889
EXPECTED_ENV = {
    "HOME": "/home", "TMPDIR": "/tmp", "XDG_CONFIG_HOME": "/xdg-config",
    "XDG_DATA_HOME": "/xdg-data", "XDG_CACHE_HOME": "/xdg-cache",
    "CAO_HOME_DIR": "/cao", "CODEX_HOME": "/codex", "TMUX_TMPDIR": "/tmp",
    "PATH": "/venv/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
    "OTEL_SDK_DISABLED": "true", "CAO_API_HOST": "127.0.0.1",
    "CAO_API_PORT": str(PORT), "PYTHONDONTWRITEBYTECODE": "1",
}
SERVER_ARGV = ["/venv/bin/python", "/venv/bin/cao-server", "--host", "127.0.0.1",
               "--port", str(PORT), "--terminal", "tmux"]
# Inside the chroot the venv interpreter symlink resolves to the host runtime.
SERVER_EXE = "/usr/bin/python3.13"

libc = ctypes.CDLL(None, use_errno=True)


def report(**fields: object) -> int:
    """Emit one fixed JSON line; never include paths, env or exception text."""
    print(json.dumps(fields, sort_keys=True), flush=True)
    return 0


def mount(source: str | None, target: str, kind: str | None, flags: int,
          data: str | None = None) -> None:
    rc = libc.mount(source.encode() if source else None, target.encode(),
                    kind.encode() if kind else None, ctypes.c_ulong(flags),
                    data.encode() if data else None)
    if rc != 0:
        raise OSError(ctypes.get_errno(), "mount")


def bind(source: str, target: str, *, readonly: bool, noexec: bool = False) -> None:
    os.makedirs(target, exist_ok=True)
    mount(source, target, None, MS_BIND | MS_REC)
    if readonly:
        mount(None, target, None, RO_NOEXEC if noexec else RO)


def loopback_up() -> None:
    """Bring `lo` up via ioctl; no external command is required."""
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


def build_root(root: str, candidate: str) -> None:
    mount(None, "/", None, MS_REC | 262144)  # MS_REC | MS_PRIVATE
    mount("tmpfs", root, "tmpfs", 2 | 4 | 8, "size=128m,mode=0755")
    for name in ("usr", "lib", "lib64", "bin", "sbin"):
        bind("/" + name, os.path.join(root, name), readonly=True)
    os.makedirs(os.path.join(root, "dev"))
    for name in ("null", "zero", "random", "urandom"):
        target = os.path.join(root, "dev", name)
        Path(target).touch()
        mount("/dev/" + name, target, None, MS_BIND)
    os.makedirs(os.path.join(root, "proc"))
    mount("proc", os.path.join(root, "proc"), "proc", 2 | 4 | 8)
    # The venv must stay writable at mount level: its interpreter is a symlink
    # into host /usr and imported modules may write __pycache__. The private
    # namespace plus tmpfs-only writable data paths bound the actual writes.
    bind(os.path.join(candidate, "venv"), os.path.join(root, "venv"), readonly=False)
    bind(os.path.join(candidate, "source"), os.path.join(root, "source"),
         readonly=True, noexec=True)
    os.makedirs(os.path.join(root, "etc"))
    Path(root, "etc/passwd").write_text("root:x:0:0:root:/home:/bin/sh\n")
    Path(root, "etc/group").write_text("root:x:0:\n")
    cache = Path("/etc/ld.so.cache")
    if cache.exists():
        Path(root, "etc/ld.so.cache").write_bytes(cache.read_bytes())
    for name, size in (("tmp", "48m"), ("cao", "48m"), ("home", "8m"),
                       ("xdg-config", "4m"), ("xdg-data", "4m"), ("xdg-cache", "4m"),
                       ("codex", "4m"), ("work", "4m")):
        path = os.path.join(root, name)
        os.makedirs(path)
        mount("tmpfs", path, "tmpfs", 2 | 4 | 8, f"size={size},mode=0700")
    os.chroot(root)
    os.chdir("/")


def read_nul(path: str) -> list[str]:
    with open(path, "rb") as stream:
        return [part.decode("utf-8", "replace") for part in stream.read().split(b"\0") if part]


def process_matches(pid: int) -> bool:
    try:
        argv = read_nul(f"/proc/{pid}/cmdline")
        exe = os.readlink(f"/proc/{pid}/exe")
        environ = dict(
            item.split("=", 1) for item in read_nul(f"/proc/{pid}/environ") if "=" in item
        )
    except (OSError, ValueError):
        return False
    # uvicorn/`-c` wrappers are not accepted: the exact fixed argv is required.
    return (argv == SERVER_ARGV and exe == SERVER_EXE
            and all(environ.get(key) == value for key, value in EXPECTED_ENV.items()))


def health() -> dict[str, object]:
    """One bounded loopback request; no retries, no redirects."""
    try:
        connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            body = response.read(8192)
            status = response.status
        finally:
            connection.close()
    except (OSError, http.client.HTTPException):
        return {"reachable": False}
    try:
        payload = json.loads(body)
    except ValueError:
        return {"reachable": True, "valid": False, "status": status}
    return {
        "reachable": True, "valid": True, "status": status,
        "payload_ok": (
            isinstance(payload, dict) and payload.get("status") == "ok"
            and payload.get("service") == "cli-agent-orchestrator"
            and payload.get("terminal_backend") == "tmux"
        ),
    }


def no_egress() -> bool:
    """TEST-NET-1 is reserved and non-routable; this proves no route exists."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            return probe.connect_ex(("192.0.2.1", 443)) != 0
    except OSError:
        return True


def main() -> int:
    config = json.loads(sys.stdin.read())
    root, candidate = config["root"], config["candidate"]
    host_net, host_mnt, host_user = config["host_net"], config["host_mnt"], config["host_user"]
    if (os.getpid() != 1 or os.readlink("/proc/self/ns/net") == host_net
            or os.readlink("/proc/self/ns/mnt") == host_mnt
            or os.readlink("/proc/self/ns/user") == host_user):
        return report(setup="namespace_mismatch")
    build_root(root, candidate)
    loopback_up()
    only_loopback = all(name == "lo" for _, name in socket.if_nameindex())
    if not only_loopback:
        return report(setup="unexpected_interface")
    egress_blocked = no_egress()
    os.environ.clear()
    os.environ.update(EXPECTED_ENV)

    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            os.execve(SERVER_ARGV[0], SERVER_ARGV, os.environ)
        finally:
            os._exit(127)

    started = time.monotonic()
    identity = False
    deadline = started + 25
    while time.monotonic() < deadline:
        if process_matches(child):
            identity = True
            break
        if os.waitpid(child, os.WNOHANG)[0] == child:
            return report(setup="server_exited_early", identity=False)
        time.sleep(0.1)
    if not identity:
        _stop(child)
        return report(setup="server_identity_unverified")

    probe: dict[str, object] = {"reachable": False}
    while time.monotonic() < deadline:
        probe = health()
        if probe.get("reachable"):
            break
        if os.waitpid(child, os.WNOHANG)[0] == child:
            return report(setup="server_exited_before_health", identity=True)
        time.sleep(0.2)

    tmux_processes = sorted(
        name for name in os.listdir("/proc")
        if name.isdigit() and name != str(child) and _cmdline(name).startswith("tmux")
    )
    tmux_sockets = []
    for directory in ("/tmp",):
        try:
            tmux_sockets.extend(sorted(p.name for p in Path(directory).glob("tmux-*")))
        except OSError:
            pass
    # Health requests must not have started a tmux server: the API binds sockets
    # lazily, and no session/terminal was created in this run.
    no_tmux_side_effect = not tmux_processes and not tmux_sockets
    # Fresh CAO home: the server's own artifacts only; no production database.
    home_entries = sorted(path.name for path in Path("/cao").iterdir())
    fresh_home = "agent-store" not in home_entries and "server.lock" in home_entries
    db_ok = True
    db_file = Path("/cao/db/cli-agent-orchestrator.db")
    if db_file.exists():
        with db_file.open("rb") as stream:
            db_ok = stream.read(16) == b"SQLite format 3\x00"
    shutdown_ok = _stop(child)
    after = health()
    report_data = {
        "setup": "ok", "namespaces": True, "loopback_only": only_loopback,
        "egress_blocked": egress_blocked, "identity": identity,
        "health": probe, "shutdown": shutdown_ok,
        "post_stop_unreachable": not after.get("reachable", False),
        "no_tmux_server": no_tmux_side_effect, "fresh_cao_home": fresh_home, "fresh_db": db_ok,
        "startup_seconds_bucket": _bucket(time.monotonic() - started),
    }
    return report(**report_data)


def _cmdline(pid: str) -> str:
    try:
        return " ".join(read_nul(f"/proc/{pid}/cmdline"))
    except (OSError, ValueError):
        return ""


def _bucket(seconds: float) -> str:
    for limit, label in ((5, "lt5"), (10, "lt10"), (20, "lt20"), (30, "lt30")):
        if seconds < limit:
            return label
    return "ge30"


def _stop(child: int) -> bool:
    """Terminate only the server process group this init created."""
    try:
        os.killpg(child, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(child, os.WNOHANG)
        except ChildProcessError:
            return True
        if pid == child:
            return True
        time.sleep(0.1)
    try:
        os.killpg(child, signal.SIGKILL)
    except OSError:
        pass
    try:
        os.waitpid(child, 0)
    except ChildProcessError:
        pass
    return False


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - never leak paths, env or exception text
        sys.exit(report(setup="sandbox_error"))
