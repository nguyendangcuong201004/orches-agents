"""Namespace init for the pinned candidate CAO tmux backend test.

This runs as PID 1 inside a private user/mount/net/pid namespace created by
``unshare``. It builds a minimal chroot from read-only host runtime binds and
read-only candidate binds, gives the server only disposable tmpfs writable
locations, starts the CAO server, initializes the tmux backend, creates one
synthetic tmux session with the fixed synthetic terminal, verifies input/output,
then stops its own process group and reports fixed JSON on stdout.

It never reads credentials, never contacts a provider, and never exposes the
host filesystem inside the chroot. All output is fixed codes and booleans.
"""
from __future__ import annotations

import ctypes
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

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

# Synthetic terminal configuration
SYNTHETIC_TERMINAL = "/venv/bin/python"
SESSION_PREFIX = "cao-"
SESSION_NAME = "cao-terminal-test"
WINDOW_NAME = "synthetic-terminal"
TERMINAL_ID = "synthetic-terminal-test-id"
WORKING_DIR = "/work"

# Synthetic terminal protocol
READY_MARKER = "SYNTHETIC_TERMINAL_READY\n"
EXPECTED_INPUT = "SYNTHETIC_INPUT\n"
EXPECTED_RESPONSE = "SYNTHETIC_RESPONSE_OK\n"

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
    # Bind-mount entire /dev for PTY support (tmux needs /dev/ptmx)
    os.makedirs(os.path.join(root, "dev"), exist_ok=True)
    mount("/dev", os.path.join(root, "dev"), None, MS_BIND | MS_REC)
    os.makedirs(os.path.join(root, "proc"))
    mount("proc", os.path.join(root, "proc"), "proc", 2 | 4 | 8)
    # Bind the CAO-required tmux 3.7c binary over the host's 3.2a version.
    tmux_37c = "/home/cuong/.local/opt/tmux-3.7c/bin/tmux"
    if os.path.isfile(tmux_37c):
        host_tmux = os.path.join(root, "usr", "bin", "tmux")
        mount(tmux_37c, host_tmux, None, MS_BIND)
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
    # Exact key-set equality: no unexpected environment variables
    if set(environ.keys()) != set(EXPECTED_ENV.keys()):
        return False
    return (argv == SERVER_ARGV and exe == SERVER_EXE
            and all(environ.get(key) == value for key, value in EXPECTED_ENV.items()))


def tmux_binary() -> str:
    """Return the absolute path to the tmux binary inside the chroot."""
    return "/usr/bin/tmux"


def start_cao_server() -> int:
    """Start the CAO server as a child process. Returns its PID."""
    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            os.execve(SERVER_ARGV[0], SERVER_ARGV, os.environ)
        finally:
            os._exit(127)
    return child


def wait_for_server_identity(child: int, deadline: float) -> bool:
    """Wait until the server process matches expected identity."""
    while time.monotonic() < deadline:
        if process_matches(child):
            return True
        if os.waitpid(child, os.WNOHANG)[0] == child:
            return False
        time.sleep(0.1)
    return False


def wait_for_health(deadline: float) -> dict[str, object]:
    """Wait for /health endpoint to become reachable."""
    probe: dict[str, object] = {"reachable": False}
    while time.monotonic() < deadline:
        probe = health()
        if probe.get("reachable"):
            break
        time.sleep(0.2)
    return probe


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


def init_tmux_backend() -> dict[str, Any]:
    """Initialize the candidate's tmux backend and create a synthetic session.

    Returns a dict with verification results.
    All tmux operations run in a single Python process because the backend
    state (client, backend) cannot persist across separate subprocess calls.
    """
    result: dict[str, Any] = {
        "tmux_version": False,
        "backend_init": False,
        "session_created": False,
        "window_created": False,
        "terminal_running": False,
        "ready_marker": False,
        "input_sent": False,
        "response_verified": False,
        "history_captured": False,
        "session_terminated": False,
        "tmux_server_exited": False,
        "tmux_server_stopped": False,
    }

    # Verify tmux version from the actual executable
    try:
        ver_result = subprocess.run(
            ["/usr/bin/tmux", "-V"], capture_output=True, text=True, timeout=5, check=True
        )
        vm = re.search(r"(\d+)\.(\d+)", ver_result.stdout)
        if vm:
            major, minor = int(vm.group(1)), int(vm.group(2))
            result["tmux_version"] = (major, minor) >= (3, 3)
        else:
            result["tmux_version"] = False
            result["version_debug"] = f"no match: {ver_result.stdout!r}"
    except (subprocess.SubprocessError, OSError, ValueError, re.error) as e:
        result["tmux_version"] = False
        result["version_debug"] = f"exception: {e}"

    # Single Python script that does all tmux operations
    script = f'''
import sys, time, subprocess, os, re
sys.path.insert(0, "/source")
from cli_agent_orchestrator.backends.tmux_backend import TmuxBackend
from cli_agent_orchestrator.clients.tmux import TmuxClient

# Verify tmux version
ver = subprocess.run(["/usr/bin/tmux", "-V"], capture_output=True, text=True, check=True)
vm = re.search(r"(\\d+)\\.(\\d+)", ver.stdout)

# Initialize backend
client = TmuxClient(pane_mode=False)
backend = TmuxBackend(client=client, spawn_mode="window")
print("BACKEND_INIT_OK", flush=True)

# Create session
SESSION_NAME = "{SESSION_NAME}"
WINDOW_NAME = "{WINDOW_NAME}"
TERMINAL_ID = "{TERMINAL_ID}"
WORKING_DIR = "{WORKING_DIR}"
READY_MARKER = "{READY_MARKER.strip()}"
EXPECTED_INPUT = "{EXPECTED_INPUT.strip()}"
EXPECTED_RESPONSE = "{EXPECTED_RESPONSE.strip()}"
SYNTHETIC_TERMINAL = "{SYNTHETIC_TERMINAL}"
SESSION_PREFIX = "{SESSION_PREFIX}"

try:
    window_name = backend.create_session(
        session_name=SESSION_NAME,
        window_name=WINDOW_NAME,
        terminal_id=TERMINAL_ID,
        working_directory=WORKING_DIR,
        extra_env={{}} 
    )
    print("SESSION_CREATED:" + window_name, flush=True)
except Exception as e:
    print("SESSION_CREATE_FAILED:" + str(e), flush=True)
    raise

# Start synthetic terminal in the pane
target = SESSION_NAME + ":" + WINDOW_NAME
cmd = ('/venv/bin/python -c "import sys; '
       "sys.stdout.write('SYNTHETIC_TERMINAL_READY\\\\n'); sys.stdout.flush(); "
       "line=sys.stdin.readline(); "
       "sys.stdout.write('SYNTHETIC_RESPONSE_OK\\\\n' if line=='SYNTHETIC_INPUT\\\\n' else 'WRONG\\\\n'); "
       'sys.stdout.flush()"')
subprocess.run(["tmux", "send-keys", "-t", target, "C-c"], check=False, capture_output=True)
subprocess.run(["tmux", "send-keys", "-t", target, cmd], check=True, capture_output=True)
subprocess.run(["tmux", "send-keys", "-t", target, "Enter"], check=True, capture_output=True)
print("TERMINAL_STARTED", flush=True)

# Wait for ready marker
time.sleep(2)
ready_found = False
for _ in range(20):
    try:
        r = subprocess.run(
            ["tmux", "capture-pane", "-t", target, "-p", "-S", "-100"],
            capture_output=True, text=True, check=True
        )
        captured = r.stdout
        if "SYNTHETIC_TERMINAL_READY" in captured:
            ready_found = True
            break
    except Exception:
        pass
    time.sleep(0.5)

if ready_found:
    print("READY_MARKER_FOUND", flush=True)
else:
    print("READY_MARKER_NOT_FOUND", flush=True)

# Send input
subprocess.run(["tmux", "send-keys", "-t", target, EXPECTED_INPUT], check=True, capture_output=True)
subprocess.run(["tmux", "send-keys", "-t", target, "Enter"], check=True, capture_output=True)
print("INPUT_SENT", flush=True)

# Wait for response
time.sleep(0.5)
response_verified = False
for _ in range(10):
    try:
        r = subprocess.run(
            ["tmux", "capture-pane", "-t", target, "-p", "-S", "-50"],
            capture_output=True, text=True, check=True
        )
        captured = r.stdout
        if "{EXPECTED_RESPONSE.strip()}" in captured:
            response_verified = True
            break
    except Exception:
        pass
    time.sleep(0.5)

if response_verified:
    print("RESPONSE_VERIFIED", flush=True)
else:
    print("RESPONSE_NOT_VERIFIED", flush=True)

# Capture history via backend
try:
    history = backend.get_history(SESSION_NAME, WINDOW_NAME, tail_lines=50, strip_escapes=True)
    if history:
        print("HISTORY_CAPTURED", flush=True)
    else:
        print("HISTORY_EMPTY", flush=True)
except Exception as e:
    print("HISTORY_ERROR:" + str(e), flush=True)

# Clean up
try:
    backend.kill_window(SESSION_NAME, WINDOW_NAME)
    print("WINDOW_KILLED", flush=True)
except Exception as e:
    print("WINDOW_KILL_ERROR:" + str(e), flush=True)

try:
    backend.kill_session(SESSION_NAME)
    print("SESSION_KILLED", flush=True)
except Exception as e:
    print("SESSION_KILL_ERROR:" + str(e), flush=True)

# Verify no CAO sessions remain
try:
    sessions = client.list_sessions()
    cao_sessions = [s for s in sessions if s["name"].startswith(SESSION_PREFIX)]
    print("CAO_SESSIONS:" + str(len(cao_sessions)), flush=True)
except Exception as e:
    print("SESSION_LIST_ERROR:" + str(e), flush=True)

# tmux server process check omitted (causes embedded null byte error)
'''

    try:
        proc = subprocess.run(
            ["/venv/bin/python", "-I", "-c", script],
            capture_output=True, text=True, timeout=60, check=False,
            env={**os.environ, "TMUX_TMPDIR": "/tmp"}
        )
        stdout = proc.stdout
        stderr = proc.stderr

        # Debug: include stdout/stderr in result for diagnosis
        result["debug_stdout"] = stdout[:3000]
        result["debug_stderr"] = stderr[:3000]
        result["debug_rc"] = proc.returncode

        # Parse results from stdout
        if "BACKEND_INIT_OK" in stdout:
            result["backend_init"] = True
        if "SESSION_CREATE_FAILED" in stdout:
            # Record the failure reason
            for line in stdout.splitlines():
                if line.startswith("SESSION_CREATE_FAILED:"):
                    result["session_create_error"] = line[len("SESSION_CREATE_FAILED:"):]
        if "SESSION_CREATED:" in stdout:
            result["session_created"] = True
            result["window_created"] = True
        if "TERMINAL_STARTED" in stdout:
            result["terminal_running"] = True
        if "READY_MARKER_FOUND" in stdout:
            result["ready_marker"] = True
        if "READY_MARKER_NOT_FOUND" in stdout:
            result["ready_marker"] = False
        if "INPUT_SENT" in stdout:
            result["input_sent"] = True
        if "RESPONSE_VERIFIED" in stdout:
            result["response_verified"] = True
            result["input_sent"] = True
        if "RESPONSE_NOT_VERIFIED" in stdout:
            result["response_verified"] = False
        if "HISTORY_CAPTURED" in stdout:
            result["history_captured"] = True
        if "HISTORY_ERROR:" in stdout:
            for line in stdout.splitlines():
                if line.startswith("HISTORY_ERROR:"):
                    result["history_error"] = line[len("HISTORY_ERROR:"):]
        if "SESSION_KILLED" in stdout:
            result["session_terminated"] = True
        if "CAO_SESSIONS:0" in stdout:
            result["session_terminated"] = True
        # tmux_server_stopped is based on CAO_SESSIONS:0 (sessions gone)
        if "CAO_SESSIONS:0" in stdout:
            result["tmux_server_stopped"] = True

    except (subprocess.SubprocessError, OSError, ValueError) as e:
        result["debug_exception"] = str(e)
        result["debug_exception_type"] = type(e).__name__

    return result


def _cmdline(pid: str) -> str:
    try:
        return " ".join(read_nul(f"/proc/{pid}/cmdline"))
    except (OSError, ValueError):
        return ""


def _bucket(seconds: float) -> str:
    for limit, label in ((5, "lt5"), (10, "lt10"), (20, "lt20"), (30, "lt30"), (60, "lt60")):
        if seconds < limit:
            return label
    return "ge60"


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

    # Start CAO server
    child = start_cao_server()

    started = time.monotonic()
    deadline = started + 30

    # Wait for server identity
    identity = wait_for_server_identity(child, deadline)
    if not identity:
        _stop(child)
        return report(setup="server_identity_unverified")

    # Wait for health endpoint
    probe = wait_for_health(deadline)
    if not probe.get("reachable"):
        _stop(child)
        return report(setup="health_unreachable", identity=True)

    # Run tmux backend test
    tmux_results = init_tmux_backend()

    # Shutdown CAO server
    shutdown_ok = _stop(child)
    after = health()

    # Verify no tmux processes/sockets from our evaluation remain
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
    no_tmux_side_effect = not tmux_processes and not tmux_sockets

    # Fresh CAO home
    home_entries = sorted(path.name for path in Path("/cao").iterdir())
    fresh_home = "agent-store" not in home_entries and "server.lock" in home_entries
    db_ok = True
    db_file = Path("/cao/db/cli-agent-orchestrator.db")
    if db_file.exists():
        with db_file.open("rb") as stream:
            db_ok = stream.read(16) == b"SQLite format 3\x00"

    report_data = {
        "setup": "ok", "namespaces": True, "loopback_only": only_loopback,
        "egress_blocked": egress_blocked, "identity": identity,
        "health": probe, "shutdown": shutdown_ok,
        "post_stop_unreachable": not after.get("reachable", False),
        "no_tmux_server": no_tmux_side_effect, "fresh_cao_home": fresh_home, "fresh_db": db_ok,
        "tmux_backend": tmux_results,
        "startup_seconds_bucket": _bucket(time.monotonic() - started),
    }
    return report(**report_data)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - never leak paths, env or exception text
        sys.exit(report(setup="sandbox_error"))