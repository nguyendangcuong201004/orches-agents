"""Fixed-fixture, fail-closed Linux namespace launcher; not a live agent runner."""
from __future__ import annotations

import fcntl
import json
import os
import signal
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ..controller import evaluate, mock_approval
from ..pilot import harness

UNSHARE = "/usr/bin/unshare"
PYTHON = "/usr/bin/python3.13"
CHILD = Path(__file__).with_name("child.py")
ENV = {"HOME": "/dev/null", "PATH": "/usr/bin:/bin", "LANG": "C"}
FIXTURES = frozenset({"probe", "fail", "timeout", "signal"})
DIMENSIONS = (
    "namespace_support", "restricted_filesystem", "workspace_access", "host_file_denial",
    "network_namespace", "host_listener_denial", "file_descriptor_isolation",
    "process_lifecycle", "resource_limiting", "provider_egress_policy",
    "authentication_isolation", "cao_api_boundary", "reviewer_isolation",
)


@dataclass(frozen=True)
class IsolationSpec:
    """Only fixed fixture names are accepted; no executable, mounts or args from manifests."""
    pilot_name: str
    fixture: Literal["probe", "fail", "timeout", "signal"] = "probe"
    network_policy: str = "none"
    filesystem_policy: str = "pilot-fixture-only"
    timeout_seconds: int = 3
    environment: tuple[str, ...] = ("HOME", "PATH", "TMPDIR")
    mount_sources: tuple[str, ...] = ("owned-workspace",)
    executable: str = PYTHON
    arguments: tuple[str, ...] = ("trusted-fixed-fixture",)
    cpu_seconds: int = 5
    file_bytes: int = 1048576
    expected_result: str = "fixture-defined"


def _result(status: str) -> dict[str, Any]:
    return {
        "status": status, "runtime_allowed": False, "actual_model_calls": 0,
        "checks": dict.fromkeys(DIMENSIONS, "unverified"), "cleanup": "not_started",
        "host_listener_positive_control": "unverified",
    }


def _validate(spec: IsolationSpec) -> tuple[Path, Path]:
    if (not isinstance(spec, IsolationSpec) or spec.fixture not in FIXTURES
            or spec.network_policy != "none" or spec.filesystem_policy != "pilot-fixture-only"
            or type(spec.timeout_seconds) is not int or spec.timeout_seconds != 3
            or spec.environment != ("HOME", "PATH", "TMPDIR")
            or spec.mount_sources != ("owned-workspace",)
            or spec.executable != PYTHON or spec.arguments != ("trusted-fixed-fixture",)
            or type(spec.cpu_seconds) is not int or spec.cpu_seconds != 5
            or type(spec.file_bytes) is not int or spec.file_bytes != 1048576
            or spec.expected_result != "fixture-defined"):
        raise ValueError("invalid policy")
    home, repo = harness._paths(spec.pilot_name)
    manifest = harness.read_manifest(spec.pilot_name)
    rules = harness.policy()
    approved = mock_approval(manifest, rules, manifest.get("target_base_revision", ""))
    if (evaluate(manifest, rules, approved)["decision"] != "accepted_dry_run"
            or manifest["role"] != "worker" or manifest["target_repository"] != str(repo)
            or manifest["target_base_revision"] != harness.BASE_REVISION
            or not harness._exact_files(repo, harness.BASE_FILES, git=True)
            or harness._git(repo, "rev-parse", "HEAD").strip() != harness.BASE_REVISION
            or harness._git(repo, "status", "--porcelain")):
        raise ValueError("pilot is not an approved pristine fixture")
    if (home.is_symlink() or home.resolve(strict=True) != home
            or home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077):
        raise ValueError("unsafe pilot directory")
    filesystem = subprocess.run(
        ["/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-T", str(home)],
        env=ENV, capture_output=True, text=True, timeout=10, check=True,
    )
    if filesystem.stdout.strip() != "ext4":
        raise ValueError("unsupported pilot filesystem")
    return home, repo


def _stop(proc: subprocess.Popen[str]) -> bool:
    """Kill only the process group created by this launcher and wait for its leader."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.communicate(timeout=5)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def launch(spec: IsolationSpec) -> dict[str, Any]:
    report = _result("policy_rejected")
    try:
        home, _ = _validate(spec)
    except (harness.PilotError, ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        return report
    report["status"] = "isolation_setup_failed"
    if not Path(UNSHARE).is_file() or not Path(PYTHON).is_file():
        report["checks"]["namespace_support"] = "blocked"
        return report
    run_dir: Path | None = None
    root: Path | None = None
    decoy_fd: int | None = None
    socket_fd: int | None = None
    proc: subprocess.Popen[str] | None = None
    try:
        run_dir = Path(tempfile.mkdtemp(prefix="isolation-", dir=home))
        root = run_dir / "root"
        workspace = run_dir / "workspace"
        root.mkdir(mode=0o700)
        workspace.mkdir(mode=0o700)
        harness._write_new(workspace / "input.txt", "synthetic input\n")
        decoy = run_dir / "outside-decoy.txt"
        harness._write_new(decoy, "harmless decoy\n")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(2)
            port = listener.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                accepted, _ = listener.accept()
                accepted.close()
            report["host_listener_positive_control"] = "verified"
            with decoy.open("rb") as stream:
                decoy_fd = fcntl.fcntl(stream.fileno(), fcntl.F_DUPFD, 200)
            socket_fd = fcntl.fcntl(listener.fileno(), fcntl.F_DUPFD, 200)
            os.set_inheritable(decoy_fd, True)
            os.set_inheritable(socket_fd, True)
            config = {
                "root": str(root), "workspace": str(workspace), "decoy": str(decoy),
                "host_net": os.readlink("/proc/self/ns/net"),
                "host_mount": os.readlink("/proc/self/ns/mnt"),
                "host_user": os.readlink("/proc/self/ns/user"),
                "port": port, "decoy_fd": decoy_fd, "socket_fd": socket_fd,
                "fixture": spec.fixture,
            }
            proc = subprocess.Popen(
                [UNSHARE, "--user", "--map-root-user", "--mount", "--net", "--pid",
                 "--fork", "--kill-child=KILL", PYTHON, "-I", "-B", str(CHILD)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=ENV, cwd=home, close_fds=True, start_new_session=True,
            )
            try:
                stdout, _ = proc.communicate(json.dumps(config), timeout=spec.timeout_seconds)
            except subprocess.TimeoutExpired:
                report["status"] = "timeout"
                report["checks"]["process_lifecycle"] = "verified" if _stop(proc) else "blocked"
                if report["checks"]["process_lifecycle"] == "blocked":
                    report["status"] = "cleanup_failed"
            except KeyboardInterrupt:
                report["status"] = "interrupted"
                report["checks"]["process_lifecycle"] = "verified" if _stop(proc) else "blocked"
                if report["checks"]["process_lifecycle"] == "blocked":
                    report["status"] = "cleanup_failed"
            else:
                try:
                    data = json.loads(stdout)
                except ValueError:
                    data = {}
                if proc.returncode == 0 and spec.fixture == "probe":
                    keys = {
                        "namespaces": ("namespace_support", "restricted_filesystem", "network_namespace"),
                        "workspace_read": ("workspace_access",),
                        "workspace_write": ("workspace_access",),
                        "host_decoy_denied": ("host_file_denial",),
                        "symlink_escape_denied": ("host_file_denial",),
                        "root_read_only": ("restricted_filesystem",),
                        "host_listener_denied": ("host_listener_denial",),
                        "loopback_only": ("network_namespace",),
                        "fd_closed": ("file_descriptor_isolation",),
                        "limits": ("resource_limiting",),
                        "file_limit_enforced": ("resource_limiting",),
                        "no_new_privs": (),
                    }
                    if set(data) == set(keys) and all(data[key] is True for key in keys):
                        report["status"] = "success"
                        for dimensions in keys.values():
                            for dimension in dimensions:
                                report["checks"][dimension] = "verified"
                        report["checks"]["process_lifecycle"] = "verified"
                    else:
                        report["status"] = "verification_failed"
                elif proc.returncode == 17 and data == {"fixture": "failed"}:
                    report["status"] = "program_failed"
                    report["checks"]["process_lifecycle"] = "verified"
                elif proc.returncode == 73 and data == {"fixture": "signal"}:
                    report["status"] = "signal_terminated"
                    report["checks"]["process_lifecycle"] = "verified"
                elif proc.returncode is not None and proc.returncode < 0:
                    report["status"] = "signal_terminated"
                else:
                    report["checks"]["namespace_support"] = "blocked"
    except (OSError, ValueError, subprocess.SubprocessError):
        if proc is not None and proc.poll() is None and not _stop(proc):
            report["status"] = "cleanup_failed"
    finally:
        if decoy_fd is not None:
            os.close(decoy_fd)
        if socket_fd is not None:
            os.close(socket_fd)
        if root is not None:
            try:
                root.rmdir()  # The private mount must have disappeared with its namespace.
                report["cleanup"] = "verified"
            except OSError:
                report["cleanup"] = "failed"
                report["status"] = "cleanup_failed"
    return report
