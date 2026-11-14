"""Independent fixed Reviewer fixture with a read-only synthetic snapshot."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from ..isolation import launcher as worker_isolation
from ..pilot import harness
from .policy import LAYER, inspect_synthetic, load_policy, policy_digest
from .snapshot import (
    DIFF_SHA256,
    hashes,
    prepare_snapshot,
    verify_pilot,
    verify_snapshot,
)

CHILD = Path(__file__).with_name("child.py")
DIMENSIONS = (
    "immutable_snapshot_validation", "read_only_filesystem", "dedicated_codex_home",
    "synthetic_mcp_inventory", "synthetic_plugin_hook_inventory", "codex_named_profile_contract",
    "model_reasoning_pin", "network_namespace", "host_local_denial", "process_lifecycle",
    "file_descriptor_isolation",
    "authentication_isolation", "effective_live_mcp_isolation", "real_provider_initialization",
)
ARGS = ["--profile", "orches_reviewer", "--model", "gpt-6.1-terra",
        "-c", 'model_reasoning_effort="xhigh"']
ASSUMPTIONS = ["synthetic fixture only; no AI review",
               "same-user tampering and effective live configuration remain unverified"]


def verdict(evidence: dict[str, Any] | None, *, passed: bool) -> dict[str, Any]:
    valid = evidence is not None and evidence == {
        "task_id": "synthetic-pilot", "acceptance_ref": "synthetic-plan",
        "base_revision": harness.BASE_REVISION, "diff_sha256": DIFF_SHA256,
        "files": hashes(), "quality_gate": "synthetic-unit-tests-passed",
        "reviewer_policy_sha256": policy_digest(),
    }
    return {
        "task_id": "synthetic-pilot", "acceptance_ref": "synthetic-plan",
        "base_revision": evidence["base_revision"] if valid and evidence else None,
        "reviewed_diff_sha256": evidence["diff_sha256"] if valid and evidence else None,
        "review_status": "complete" if valid and passed else "incomplete",
        "findings": [], "evidence_refs": ["synthetic-snapshot", "synthetic-unit-tests"] if valid else [],
        "unverified_assumptions": ASSUMPTIONS.copy(),
        "verdict": "approved" if valid and passed else "blocked",
        "runtime_allowed": False,
    }


def validate_verdict(value: Any, evidence: dict[str, Any] | None, *, passed: bool) -> bool:
    """Accept only the exact locally generated fixture report, never arbitrary model text."""
    return isinstance(value, dict) and value == verdict(evidence, passed=passed)


def make_environment(directory: Path) -> None:
    directory.mkdir(mode=0o700)
    for name in ("home", "codex", "xdg-config", "xdg-data", "xdg-cache"):
        (directory / name).mkdir(mode=0o700)
    harness._write_new(directory / "codex/config.toml", "")
    harness._write_new(directory / "codex/orches_reviewer.config.toml", LAYER)
    for path in (directory / "codex/config.toml", directory / "codex/orches_reviewer.config.toml"):
        path.chmod(0o600)


def inspect_environment(directory: Path) -> bool:
    if (directory.is_symlink() or not directory.is_dir()
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            or {x.name for x in directory.iterdir()}
            != {"home", "codex", "xdg-config", "xdg-data", "xdg-cache"}):
        return False
    for name in ("home", "codex", "xdg-config", "xdg-data", "xdg-cache"):
        path = directory / name
        if (path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid()
                or path.stat().st_mode & 0o077):
            return False
        if name != "codex" and list(path.iterdir()):
            return False
    codex = directory / "codex"
    if {x.name for x in codex.iterdir()} != {"config.toml", "orches_reviewer.config.toml"}:
        return False
    files = {}
    for path in codex.iterdir():
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
                or path.stat().st_uid != os.getuid()
                or path.stat().st_mode & 0o077):
            return False
        files[path.name] = path.read_text(encoding="utf-8")
    return inspect_synthetic(files, {}, ARGS, load_policy())


def smoke(name: str, *, fixture: Literal["probe", "fail", "timeout", "signal"] = "probe") -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "blocked", "reason": "invalid_evidence", "runtime_allowed": False,
        "actual_model_calls": 0, "checks": dict.fromkeys(DIMENSIONS, "unverified"),
        "host_listener_positive_control": "unverified", "cleanup": "not_started",
        "review": verdict(None, passed=False), "evidence": None,
    }
    evidence = None
    if fixture not in ("probe", "fail", "timeout", "signal"):
        return report
    try:
        home, _ = harness._paths(name)
        if home.is_symlink() or home.resolve(strict=True) != home or home.stat().st_uid != os.getuid() \
                or home.stat().st_mode & 0o077:
            return report
        filesystem = subprocess.run(
            ["/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-T", str(home)],
            env=worker_isolation.ENV, capture_output=True, text=True, timeout=10, check=True,
        )
        if filesystem.stdout.strip() != "ext4":
            return report
        evidence = verify_pilot(name)
    except (harness.PilotError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return report
    report["evidence"] = evidence
    report["review"] = verdict(evidence, passed=False)
    if not Path(worker_isolation.UNSHARE).is_file() or not Path(worker_isolation.PYTHON).is_file():
        report["reason"] = "namespace_unavailable"
        return report
    root = None
    directory = None
    decoy_fd = None
    socket_fd = None
    proc = None
    try:
        directory = Path(tempfile.mkdtemp(prefix="reviewer-", dir=home))
        (directory / "reports").mkdir(mode=0o700)
        root = directory / "root"
        root.mkdir(mode=0o700)
        snapshot = directory / "snapshot"
        prepare_snapshot(name, snapshot, evidence)
        environment = directory / "environment"
        make_environment(environment)
        if not inspect_environment(environment) or not verify_snapshot(snapshot, evidence):
            raise ValueError("synthetic fixture mismatch")
        decoy = directory / "outside-decoy"
        harness._write_new(decoy, "harmless synthetic decoy\n")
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
                "root": str(root), "snapshot": str(snapshot), "environment": str(environment),
                "decoy": str(decoy), "host_net": os.readlink("/proc/self/ns/net"),
                "host_mount": os.readlink("/proc/self/ns/mnt"), "host_user": os.readlink("/proc/self/ns/user"),
                "port": port, "decoy_fd": decoy_fd, "socket_fd": socket_fd,
                "hashes": evidence["files"], "fixture": fixture,
                "layer_hash": hashlib.sha256(LAYER.encode()).hexdigest(),
            }
            proc = subprocess.Popen(
                [worker_isolation.UNSHARE, "--user", "--map-root-user", "--mount", "--net",
                 "--pid", "--fork", "--kill-child=KILL", worker_isolation.PYTHON,
                 "-I", "-B", str(CHILD)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=worker_isolation.ENV, cwd=home, close_fds=True, start_new_session=True,
            )
            try:
                stdout, _ = proc.communicate(json.dumps(config), timeout=3)
            except subprocess.TimeoutExpired:
                report["reason"] = "timeout" if worker_isolation._stop(proc) else "cleanup_failed"
            except KeyboardInterrupt:
                report["reason"] = "interrupted" if worker_isolation._stop(proc) else "cleanup_failed"
            else:
                try:
                    data = json.loads(stdout)
                except ValueError:
                    data = {}
                keys = {"snapshot_matches", "write_denied", "create_denied", "delete_denied",
                        "rename_denied", "outside_denied", "direct_host_denied",
                        "host_listener_denied", "environment_exact",
                        "codex_inventory_exact", "namespaces", "fd_closed"}
                if (proc.returncode == 0 and fixture == "probe" and isinstance(data, dict)
                        and set(data) == keys and all(data[key] is True for key in keys)
                        and verify_snapshot(snapshot, evidence) and inspect_environment(environment)):
                    report["status"] = "passed"
                    report["reason"] = "synthetic_review_complete"
                    report["review"] = verdict(evidence, passed=True)
                    for key in ("immutable_snapshot_validation", "read_only_filesystem",
                                "dedicated_codex_home", "synthetic_mcp_inventory",
                                "synthetic_plugin_hook_inventory", "model_reasoning_pin",
                                "network_namespace", "host_local_denial", "process_lifecycle",
                                "file_descriptor_isolation"):
                        report["checks"][key] = "verified"
                elif proc.returncode == 17 and data == {"fixture": "failed"}:
                    report["reason"] = "program_failed"
                elif proc.returncode == 73 and data == {"fixture": "signal"}:
                    report["reason"] = "signal_terminated"
                else:
                    report["reason"] = "isolation_or_snapshot_verification_failed"
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        report["reason"] = "isolation_setup_failed"
        if proc is not None and proc.poll() is None and not worker_isolation._stop(proc):
            report["reason"] = "cleanup_failed"
    finally:
        if decoy_fd is not None:
            os.close(decoy_fd)
        if socket_fd is not None:
            os.close(socket_fd)
        if root is not None:
            try:
                root.rmdir()
                report["cleanup"] = "failed" if report["reason"] == "cleanup_failed" else "verified"
            except OSError:
                report["cleanup"] = "failed"
                report["status"] = "blocked"
                report["reason"] = "cleanup_failed"
                report["review"] = verdict(evidence, passed=False)
        if directory is not None:
            try:
                harness._write_new(directory / "reports/result.json",
                                   json.dumps(report, sort_keys=True, indent=2) + "\n")
            except OSError:
                report["status"] = "blocked"
                report["reason"] = "report_write_failed"
                report["review"] = verdict(evidence, passed=False)
    return report
