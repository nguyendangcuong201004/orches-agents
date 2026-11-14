"""Owned synthetic-process health and shutdown fixture. Never runs CAO."""
from __future__ import annotations

import json
import os
import select
import signal
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from ..isolation.launcher import _stop
from ..preflight import PROJECT

CHILD = Path(__file__).with_name("fixture_child.py")
PYTHON = "/usr/bin/python3.13"
MODES = frozenset({"normal", "startup_fail", "health_fail", "timeout", "cleanup_fail"})


def exercise(*, mode: Literal["normal", "startup_fail", "health_fail", "timeout", "cleanup_fail"]
             = "normal") -> dict[str, Any]:
    """Run only our fixed stand-in; this cannot start the candidate server."""
    report: dict[str, Any] = {
        "status": "setup_failed", "scope": "synthetic_unix_socket_fixture_only",
        "runtime_allowed": False, "candidate_started": False, "environment": "unverified",
        "process_identity": "unverified", "health": "not_checked", "shutdown": "unverified",
        "cleanup": "unverified", "endpoint_unavailable_after_stop": "unverified",
    }
    if mode not in MODES:
        report["status"] = "policy_rejected"
        return report
    base = PROJECT / "tmp"
    if base.is_symlink() or (base.exists() and base.resolve() != base):
        report["status"] = "policy_rejected"
        return report
    base.mkdir(mode=0o700, exist_ok=True)
    # The created directory and fixed evidence are intentionally retained.
    directory = Path(tempfile.mkdtemp(prefix="runtime-lifecycle-", dir=base))
    socket_path = directory / "fixture.sock"
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    env = {"HOME": str(directory), "XDG_CONFIG_HOME": str(directory),
           "XDG_DATA_HOME": str(directory), "XDG_CACHE_HOME": str(directory),
           "CAO_HOME_DIR": str(directory), "CODEX_HOME": str(directory),
           "TMPDIR": str(directory), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            [PYTHON, "-I", "-B", str(CHILD)], env=env, cwd=directory,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            close_fds=True, text=True, start_new_session=True,
        )
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(json.dumps({"mode": mode, "socket": "fixture.sock", "environment": env}) + "\n")
        proc.stdin.flush()
        ready, _, _ = select.select([proc.stdout], [], [], 2)
        if not ready:
            report["status"] = "timeout"
        else:
            line = proc.stdout.readline()
            try:
                data = json.loads(line)
            except ValueError:
                data = {}
            if (not isinstance(data, dict) or set(data) != {"ready", "pid", "pgid", "env_matches"}
                    or data["ready"] is not True or data["pid"] != proc.pid
                    or data["pgid"] != proc.pid or data["env_matches"] is not True):
                report["status"] = "startup_failed"
            else:
                report["environment"] = "verified"
                report["process_identity"] = "verified"
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(1)
                    client.connect(f"/proc/self/fd/{directory_fd}/fixture.sock")
                    client.sendall(b"fixture-health")
                    report["health"] = "verified" if client.recv(64) == b"fixture-ok" else "failed"
                report["status"] = "passed" if report["health"] == "verified" else "health_failed"
    except (OSError, ValueError, subprocess.SubprocessError):
        report["status"] = "setup_failed"
    finally:
        if proc is not None:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=2)
                    report["shutdown"] = "verified"
                except (OSError, subprocess.TimeoutExpired):
                    report["shutdown"] = "forced" if _stop(proc) else "failed"
            else:
                proc.wait()
                report["shutdown"] = "already_exited"
            if proc.poll() is not None:
                try:
                    proc.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    report["shutdown"] = "failed"
                try:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                        probe.settimeout(1)
                        unavailable = probe.connect_ex(f"/proc/self/fd/{directory_fd}/fixture.sock") != 0
                    report["endpoint_unavailable_after_stop"] = "verified" if unavailable else "failed"
                except OSError:
                    report["endpoint_unavailable_after_stop"] = "unverified"
        report["cleanup"] = "failed" if socket_path.exists() else "verified"
        if (report["cleanup"] == "failed" or report["shutdown"] == "failed"
                or report["endpoint_unavailable_after_stop"] == "failed"):
            report["status"] = "cleanup_failed"
        try:
            with (directory / "report.json").open("x", encoding="utf-8") as output:
                json.dump(report, output, sort_keys=True)
                output.write("\n")
        except OSError:
            report["status"] = "report_write_failed"
        os.close(directory_fd)
    return report
