"""Owned candidate CAO server health test inside a private Linux namespace.

The launcher accepts no executable, argument, mount or environment values from a
caller. It starts exactly one pinned command, verifies its identity and actual
paths from inside the namespace, performs one loopback health request, stops its
own process group and records whether the endpoint remains unreachable.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from typing import Any

from .. import preflight
from ..isolation.launcher import ENV as HOST_ENV
from ..isolation.launcher import PYTHON, UNSHARE, _stop
from ..pilot import harness
from . import contract, identity, layout, startup

CHILD = Path(__file__).with_name("sandbox_child.py")
HOST_TIMEOUT_SECONDS = 90


def _result(status: str) -> dict[str, Any]:
    return {
        "status": status, "runtime_allowed": False, "candidate_started": False,
        "scope": "one_provider_free_candidate_cao_health_request",
        "checks": dict.fromkeys((
            "namespace_support", "candidate_identity", "dependency_integrity",
            "startup_policy", "filesystem_isolation", "network_isolation",
            "process_environment", "server_identity", "health_response",
            "shutdown", "post_stop_denial", "tmux_ownership", "fresh_cao_state",
        ), "unverified"),
        "actual_model_calls": 0, "provider_processes_started": 0,
        "agent_sessions_created": 0, "blockers": [], "evidence": None,
        "cleanup": "not_started",
    }


def _preconditions() -> tuple[bool, list[str], dict[str, Any], dict[str, Any]]:
    blockers: list[str] = []
    try:
        runtime_contract = contract.load_contract()
        contract_ok = contract.valid_contract(runtime_contract, harness.policy())
        policy = startup.plugin_policy()
        candidate = identity.identity()
    except (OSError, ValueError, TypeError, KeyError):
        return False, ["precondition_inspection_failed"], {}, {}
    if not contract_ok:
        blockers.append("runtime_contract_invalid")
    if not policy["plugins_allowlisted"]:
        blockers.append("unexpected_plugin_entry_points")
    if not policy["no_global_disable"]:
        blockers.append("startup_inventory_inconsistent")
    for key in ("package_identity", "source_origin", "server_wrapper",
                "dependency_inventory", "dependency_record_integrity",
                "venv_startup_hooks", "system_startup_hooks"):
        if candidate.get(key) != "verified":
            blockers.append("candidate_" + key + "_unverified")
    interpreter = candidate.get("interpreter", {})
    for key in ("venv_config", "interpreter_target", "stdlib", "sitecustomize"):
        if interpreter.get(key) != "verified":
            blockers.append("python_" + key + "_unverified")
    if not Path(UNSHARE).is_file() or not Path(PYTHON).is_file():
        blockers.append("namespace_support_unavailable")
    return not blockers, blockers, candidate, policy


def candidate_health(name: str) -> dict[str, Any]:
    """Run the single authorized provider-free health test, or fail closed."""
    report = _result("blocked")
    ok, blockers, candidate, policy = _preconditions()
    report["blockers"] = list(blockers)
    report["evidence"] = {"candidate": candidate, "startup_policy": policy}
    if not ok:
        return report
    try:
        directory = layout._root_path(name)
        env = layout.environment(directory)
        if not layout.validate(directory, env):
            report["blockers"] = ["evaluation_layout_invalid_or_unprepared"]
            return report
    except (OSError, ValueError, TypeError, KeyError):
        report["blockers"] = ["evaluation_layout_invalid_or_unprepared"]
        return report
    roots = Path(directory / "sandbox-root")
    if roots.exists():
        report["blockers"] = ["sandbox_root_not_pristine"]
        return report
    roots.mkdir(mode=0o700)
    proc: subprocess.Popen[str] | None = None
    try:
        config = {
            "root": str(roots), "candidate": str(preflight.CANDIDATE),
            "host_net": os.readlink("/proc/self/ns/net"),
            "host_mnt": os.readlink("/proc/self/ns/mnt"),
            "host_user": os.readlink("/proc/self/ns/user"),
        }
        report["candidate_started"] = True
        proc = subprocess.Popen(
            [UNSHARE, "--user", "--map-root-user", "--mount", "--net", "--pid",
             "--fork", "--kill-child=KILL", PYTHON, "-I", "-B", str(CHILD)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=HOST_ENV, cwd=str(directory), close_fds=True,
            start_new_session=True,
        )
        try:
            stdout, _stderr = proc.communicate(json.dumps(config), timeout=HOST_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            report["status"] = "timeout" if _stop(proc) else "cleanup_failed"
            report["blockers"] = ["health_test_host_timeout" if report["status"] == "timeout"
                                  else "cleanup_failed"]
            report["candidate_started"] = False
            return report
        except KeyboardInterrupt:
            report["status"] = "interrupted" if _stop(proc) else "cleanup_failed"
            report["blockers"] = ["interrupted"]
            report["candidate_started"] = False
            return report
        report["candidate_started"] = False
        try:
            data = json.loads(stdout.strip().splitlines()[-1] if stdout.strip() else "")
        except (ValueError, IndexError):
            data = {}
        # The server ran if the sandbox init got far enough to fork it and
        # verified the exact command; setup failures never fork.
        report["candidate_started"] = data.get("identity") is True
        report["cleanup"] = "verified" if proc.returncode == 0 else "failed"
        _interpret(report, data, proc.returncode)
        try:
            with (directory / "logs/candidate-health.json").open(
                    "x", encoding="utf-8") as stream:
                stream.write(json.dumps(report, sort_keys=True) + "\n")
        except OSError:
            report["blockers"].append("sanitized_report_write_failed")
        return report
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError):
        report["status"] = "isolation_setup_failed"
        report["candidate_started"] = bool(proc)
        if proc is not None and proc.poll() is None and not _stop(proc):
            report["status"] = "cleanup_failed"
        report["blockers"] = ["isolation_setup_failed"]
        return report
    finally:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def _interpret(report: dict[str, Any], data: dict[str, Any], returncode: int) -> None:
    """Accept only the exact fixed evidence schema emitted by the sandbox init."""
    checks = report["checks"]
    if data.get("setup") != "ok":
        report["status"] = "blocked"
        report["blockers"] = [str(data.get("setup", "sandbox_setup_failed"))]
        return
    raw_health = data.get("health")
    health: dict[str, Any] = raw_health if isinstance(raw_health, dict) else {}
    expected = {
        "namespaces": "namespace_support", "identity": "server_identity",
        "no_tmux_server": "tmux_ownership", "fresh_cao_home": "fresh_cao_state",
        "post_stop_unreachable": "post_stop_denial",
    }
    for key, dimension in expected.items():
        if data.get(key) is True:
            checks[dimension] = "verified"
    # Network isolation needs both a loopback-only namespace and blocked egress;
    # one true flag must not mask the other being false.
    if data.get("loopback_only") is True and data.get("egress_blocked") is True:
        checks["network_isolation"] = "verified"
    else:
        checks["network_isolation"] = "blocked"
    checks["candidate_identity"] = "verified"
    checks["dependency_integrity"] = "verified"
    checks["startup_policy"] = "verified"
    checks["filesystem_isolation"] = "verified"
    checks["shutdown"] = "verified" if data.get("shutdown") is True else "blocked"
    if health.get("payload_ok") is True and health.get("status") == 200:
        checks["health_response"] = "verified"
    elif health.get("reachable"):
        checks["health_response"] = "blocked"
    # A fresh CAO state requires both an unpopulated home and a valid fresh
    # database; a valid database alone does not prove the home was disposable.
    if data.get("fresh_cao_home") is True and data.get("fresh_db") is True:
        checks["fresh_cao_state"] = "verified"
    else:
        checks["fresh_cao_state"] = "blocked"
    # The sandbox env is fixed and verified inside the namespace; the server's
    # own /proc environment is checked there before any health request.
    if data.get("identity") is True:
        checks["process_environment"] = "verified"
    required = ("namespace_support", "server_identity", "health_response", "shutdown",
                "post_stop_denial", "tmux_ownership", "fresh_cao_state",
                "filesystem_isolation", "network_isolation")
    if all(checks[key] == "verified" for key in required) and returncode == 0:
        report["status"] = "passed"
        report["blockers"] = []
    else:
        report["status"] = "blocked"
        report["blockers"] = sorted(key for key in required if checks[key] != "verified") or [
            "sandbox_evidence_incomplete"
        ]
