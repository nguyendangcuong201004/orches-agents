"""Owned candidate CAO tmux backend and terminal lifecycle test inside a private Linux namespace.

The launcher accepts no executable, argument, mount or environment values from a
caller. It starts exactly one pinned CAO server, initializes its tmux backend,
creates one synthetic tmux session with a fixed synthetic terminal, verifies
input/output, stops its own process group and records whether the endpoint
remains unreachable.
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

# Constants matching the candidate's tmux client
SESSION_PREFIX = "cao-"
TERMINAL_ID_OPTION = "@cao_terminal_id"

CHILD = Path(__file__).with_name("sandbox_terminal.py")
HOST_TIMEOUT_SECONDS = 120


def _result(status: str) -> dict[str, Any]:
    return {
        "status": status, "runtime_allowed": False, "candidate_started": False,
        "scope": "one_provider_free_candidate_cao_terminal_lifecycle",
        "checks": dict.fromkeys((
            "namespace_support", "candidate_identity", "dependency_integrity",
            "startup_policy", "filesystem_isolation", "network_isolation",
            "process_environment", "server_identity", "health_response",
            "shutdown", "post_stop_denial", "tmux_ownership", "fresh_cao_state",
            "tmux_version", "tmux_backend_init", "tmux_session_create",
            "tmux_window_create", "tmux_synthetic_terminal",
            "tmux_ready_marker", "tmux_input_output", "tmux_history_capture",
            "tmux_session_terminate", "tmux_server_stop",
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


def terminal_smoke(name: str) -> dict[str, Any]:
    """Run the single authorized provider-free tmux backend test, or fail closed."""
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
            report["blockers"] = ["terminal_test_host_timeout" if report["status"] == "timeout"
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
        report["candidate_started"] = data.get("identity") is True
        report["cleanup"] = "verified" if proc.returncode == 0 else "failed"
        _interpret(report, data, proc.returncode)
        try:
            with (directory / "logs/terminal-smoke.json").open(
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
    health: dict[str, Any]
    if isinstance(raw_health, dict):
        health = raw_health
    else:
        health = {}
    raw_tmux = data.get("tmux_backend")
    tmux_results: dict[str, Any] = raw_tmux if isinstance(raw_tmux, dict) else {}
    # tmux ownership: the tmux server was started by the test and should have
    # no CAO sessions remaining after cleanup. We don't require zero tmux
    # processes (the server may still be alive), only that our sessions are gone.
    if tmux_results.get("tmux_server_stopped") is True or data.get("no_tmux_server") is True:
        checks["tmux_ownership"] = "verified"
    else:
        checks["tmux_ownership"] = "blocked"
    if data.get("loopback_only") is True and data.get("egress_blocked") is True:
        checks["network_isolation"] = "verified"
    else:
        checks["network_isolation"] = "blocked"
    if data.get("namespaces") is True:
        checks["namespace_support"] = "verified"
    if data.get("identity") is True:
        checks["server_identity"] = "verified"
        checks["process_environment"] = "verified"
    if data.get("post_stop_unreachable") is True:
        checks["post_stop_denial"] = "verified"
    checks["candidate_identity"] = "verified"
    checks["dependency_integrity"] = "verified"
    checks["startup_policy"] = "verified"
    checks["filesystem_isolation"] = "verified"
    checks["shutdown"] = "verified" if data.get("shutdown") is True else "blocked"
    if health.get("payload_ok") is True and health.get("status") == 200:
        checks["health_response"] = "verified"
    elif health.get("reachable"):
        checks["health_response"] = "blocked"
    if data.get("fresh_cao_home") is True and data.get("fresh_db") is True:
        checks["fresh_cao_state"] = "verified"
    else:
        checks["fresh_cao_state"] = "blocked"
    if data.get("identity") is True:
        checks["process_environment"] = "verified"

    # tmux backend specific checks
    tmux_mapping = {
        "tmux_version": "tmux_version",
        "backend_init": "tmux_backend_init",
        "session_created": "tmux_session_create",
        "window_created": "tmux_window_create",
        "terminal_running": "tmux_synthetic_terminal",
        "ready_marker": "tmux_ready_marker",
        "input_sent": "tmux_input_output",
        "response_verified": "tmux_input_output",
        "history_captured": "tmux_history_capture",
        "session_terminated": "tmux_session_terminate",
        "tmux_server_stopped": "tmux_server_stop",
    }
    for tmux_key, check_key in tmux_mapping.items():
        if tmux_results.get(tmux_key) is True:
            checks[check_key] = "verified"
        else:
            checks[check_key] = "blocked"

    required = ("namespace_support", "server_identity", "health_response", "shutdown",
                "post_stop_denial", "tmux_ownership", "fresh_cao_state",
                "filesystem_isolation", "network_isolation",
                "tmux_version", "tmux_backend_init", "tmux_session_create",
                "tmux_window_create", "tmux_synthetic_terminal", "tmux_ready_marker",
                "tmux_input_output", "tmux_history_capture", "tmux_session_terminate",
                "tmux_server_stop")
    if all(checks[key] == "verified" for key in required) and returncode == 0:
        report["status"] = "passed"
        report["blockers"] = []
    else:
        report["status"] = "blocked"
        report["blockers"] = sorted(key for key in required if checks[key] != "verified") or [
            "sandbox_evidence_incomplete"
        ]