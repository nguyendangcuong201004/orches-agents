"""Evidence-scoped offline decision; synthetic findings cannot authorize runtime."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

from ..controller import evaluate, load_json, mock_approval
from ..pilot import harness
from ..preflight import PROJECT
from ..reviewer_runtime import launcher as reviewer
from ..reviewer_runtime import snapshot as reviewer_snapshot
from . import contract, identity, layout, startup


def _item(status: str, evidence: str, scope: str, limitation: str) -> dict[str, str]:
    return {"status": status, "evidence": evidence, "scope": scope, "limitation": limitation}


def _pilot_evidence(name: str) -> tuple[bool, str]:
    """Check local synthetic artifacts for consistency, not authenticity."""
    try:
        home, _ = harness._paths(name)
        evidence = reviewer_snapshot.verify_pilot(name)
        paths = list(home.glob("reviewer-*/reports/result.json"))
        if not paths:
            return True, "unverified"
        if len(paths) > 100:
            return True, "blocked"
        expected_checks = dict.fromkeys(reviewer.DIMENSIONS, "unverified")
        for key in ("immutable_snapshot_validation", "read_only_filesystem", "dedicated_codex_home",
                    "synthetic_mcp_inventory", "synthetic_plugin_hook_inventory", "model_reasoning_pin",
                    "network_namespace", "host_local_denial", "process_lifecycle",
                    "file_descriptor_isolation"):
            expected_checks[key] = "verified"
        for path in paths:
            if any(part.is_symlink() for part in (path, path.parent, path.parent.parent)):
                return True, "blocked"
            data = load_json(path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or set(data) != {
                "status", "reason", "runtime_allowed", "actual_model_calls", "checks",
                "host_listener_positive_control", "cleanup", "review", "evidence",
            } or data.get("status") != "passed" or data.get("reason") != "synthetic_review_complete"
                    or data.get("runtime_allowed") is not False
                    or type(data.get("actual_model_calls")) is not int
                    or data["actual_model_calls"] != 0 or data.get("evidence") != evidence
                    or data.get("checks") != expected_checks or data.get("cleanup") != "verified"
                    or data.get("host_listener_positive_control") != "verified"
                    or not reviewer.validate_verdict(data.get("review"), evidence, passed=True)):
                return True, "blocked"
        return True, "verified"
    except (harness.PilotError, OSError, UnicodeError, ValueError, TypeError, KeyError,
            RecursionError, subprocess.SubprocessError):
        return False, "blocked"


def assess(pilot_name: str | None = None) -> dict[str, Any]:
    """Read-only assessment; never create a runtime or execute a candidate."""
    rules = harness.policy()
    runtime_contract = contract.load_contract()
    contract_ok = contract.valid_contract(runtime_contract, rules)
    candidate = identity.identity()
    for key in ("dependency_record_integrity", "dependency_provenance",
                "dependency_security_review", "system_startup_hooks"):
        candidate.setdefault(key, "unverified")
    manifest = load_json((PROJECT / "config/example-task.json").read_text(encoding="utf-8"))
    admission = evaluate(manifest, rules, mock_approval(manifest, rules, manifest["target_base_revision"]))
    candidate_complete = all(candidate.get(key) == "verified" for key in (
        "package_identity", "source_origin", "server_wrapper", "dependency_inventory",
    ))
    try:
        startup_policy = startup.plugin_policy()
    except (OSError, ValueError, TypeError, KeyError):
        startup_policy = {"plugins_allowlisted": False}
    checks = {
        "admission": _item("verified" if admission["decision"] == "accepted_dry_run" else "blocked",
                           "config/example-task.json", "mock-only example", "not human approval"),
        "runtime_contract": _item("verified" if contract_ok else "blocked", "config/runtime-contract.json",
                                  "exact proposed policy", "not runtime enforcement"),
        "candidate_identity": _item("verified" if candidate_complete else "blocked",
                                    "candidate-07a recorded wheel and source",
                                    "source and installed candidate package", "interpreter/dependencies unverified"),
        "dependency_integrity": _item(candidate["dependency_record_integrity"], "installed RECORD files",
                                      "sha256-listed installed files across 118 distributions",
                                      "local RECORD only; not upstream provenance"),
        "dependency_provenance": _item(candidate["dependency_provenance"], "recorded wheel and inventory pins",
                                       "candidate source and project wheel", "no upstream attestation"),
        "dependency_security_review": _item(candidate["dependency_security_review"], "no audit performed",
                                            "dependency inventory", "no vulnerability scan"),
        "startup_policy": _item("verified" if startup_policy["plugins_allowlisted"] else "blocked",
                                "config/candidate-startup-inventory.json",
                                "pinned startup call graph", "no supported global plugin/flow disable"),
        "python_startup_hooks": _item(candidate["system_startup_hooks"], "system Python and venv paths",
                                      "static file inspection", "interpreter bytes locally pinned only"),
        "candidate_infrastructure": _item("unverified", "runtime/candidate.py + sandbox_child.py",
                                          "provider-free namespace health test",
                                          "not run by this read-only assessment"),
        "runtime_environment": _item("unverified", "runtime layout contract", "planned variables",
                                     "actual candidate process environment not observed"),
        "synthetic_worker": _item("unverified", "tests/isolation/test_isolation.py", "separate fixture",
                                  "not evaluated by this read-only command"),
        "advisory_policy": _item("unverified", "runtime/network.py", "AdvisoryNetworkPolicy",
                                 "cooperative Python-level check only; not OS enforcement"),
        "network_namespace_separation": _item("unverified", "runtime/network_smoke.py",
                                              "private Linux network namespace",
                                              "not run by this read-only assessment"),
        "direct_host_connect_denial": _item("unverified", "runtime/network_smoke.py",
                                            "direct TCP connect from worker namespace",
                                            "not run by this read-only assessment"),
        "approved_synthetic_ipc": _item("unverified", "runtime/network.py",
                                        "controlled Unix socketpair IPC",
                                        "not run by this read-only assessment"),
        "unauthorized_ipc_denial": _item("unverified", "runtime/network.py",
                                         "strict IPC schema enforcement",
                                         "not run by this read-only assessment"),
        "descriptor_isolation": _item("unverified", "runtime/sandbox_network.py",
                                      "inherited descriptor audit",
                                      "not run by this read-only assessment"),
        "process_cleanup": _item("unverified", "runtime/network_smoke.py",
                                 "owned process and namespace cleanup",
                                 "not run by this read-only assessment"),
        "real_provider_egress": _item("blocked", "docs/provider-network-isolation.md",
                                      "real provider endpoint", "not implemented"),
        "real_provider_authentication": _item("blocked", "docs/provider-network-isolation.md",
                                             "provider credentials", "not implemented"),
        "synthetic_reviewer": _item("unverified", "tests/reviewer_runtime/test_reviewer.py", "separate fixture",
                                    "not evaluated by this read-only command"),
        "live_worker": _item("blocked", "docs/worker-runtime-isolation.md", "real OpenCode",
                             "no provider egress, dependencies or runtime boundary verified"),
        "opencode_worker": _item("unverified", "runtime/worker_preflight.py + config/opencode-worker.json",
                                 "offline OpenCode contract and managed profile",
                                 "not evaluated by this read-only assessment; run worker-preflight"),
        "opencode_model_pin": _item("unverified", "config/opencode-worker.json",
                                    "pinned free-tier model", "effective CLI routing not exercised"),
        "managed_worker_permissions": _item("unverified", "config/opencode-worker.json",
                                            "config-level deny rules", "effective tool isolation not proven"),
        "provider_transport": _item("blocked", "docs/provider-network-isolation.md",
                                    "approved provider egress", "real transport adapter not implemented"),
        "human_approval": _item("blocked", "docs/roadmap.md",
                                "one-use operator authorization", "durable trusted mechanism not available"),
        "cost_ceiling": _item("blocked", "docs/roadmap.md",
                              "bounded usage and time", "enforced budget/stop not implemented"),
        "live_reviewer": _item("blocked", "docs/reviewer-runtime-isolation.md", "real Codex",
                               "effective MCP/plugins, authentication and overrides unverified"),
        "mcp_plugins": _item("blocked", "candidate startup entry points", "candidate startup",
                             "five built-in event plugins load; no verified disable control"),
        "repository_revision": _item("unverified", "manifest base revision", "syntactic admission",
                                     "no actual pilot revision verified"),
        "human_authorization": _item("blocked", "operator approval design", "no approval service",
                                     "mock approval is not live authorization"),
        "provider_network": _item("blocked", "no-egress synthetic fixtures", "no inference route",
                                  "approved egress and CAO API separation not implemented"),
        "credentials": _item("blocked", "no credential provisioning", "provider authentication",
                             "operator-approved isolated provisioning not implemented"),
        "cost_controls": _item("unverified", "config/runtime-contract.json", "proposed 3 calls, no retries",
                               "not enforced at a live provider boundary"),
        "stop_recovery": _item("blocked", "candidate startup not attempted", "real candidate process",
                               "no owned CAO process or endpoint shutdown verified"),
        "terminal_backend": _item("unverified", "runtime/terminal.py + sandbox_terminal.py",
                                  "provider-free tmux backend lifecycle",
                                  "not run by this read-only assessment"),
    }
    if pilot_name is not None:
        revision_ok, report_status = _pilot_evidence(pilot_name)
        checks["repository_revision"] = _item(
            "verified" if revision_ok else "blocked", "synthetic pilot diff and files",
            "current fixed synthetic fixture only", "same-user changes and real revision unverified",
        )
        checks["reviewer_evidence_consistency"] = _item(
            report_status, "synthetic Reviewer report", "local data structure and digest binding only",
            "same-user report is forgeable; no live review or process identity established",
        )
    return {"status": "no_go", "runtime_allowed": False, "candidate": candidate,
            "checks": checks, "live_ready": False}


def infrastructure_smoke(name: str) -> dict[str, Any]:
    """Fail closed before any candidate execution; no server start path exists."""
    try:
        directory = layout._root_path(name)
        layout_valid = layout.validate(directory, layout.environment(directory))
        current_contract = contract.valid_contract(contract.load_contract(), harness.policy())
        candidate = identity.identity()
    except (OSError, ValueError, TypeError, KeyError):
        return {"status": "blocked", "runtime_allowed": False,
                "reason": "input_or_precondition_unverifiable", "candidate_started": False}
    blockers = []
    if not layout_valid:
        blockers.append("evaluation_layout_invalid_or_unprepared")
    if not current_contract:
        blockers.append("runtime_contract_invalid")
    if candidate["package_identity"] != "verified" or candidate["source_origin"] != "verified" \
            or candidate["server_wrapper"] != "verified":
        blockers.append("candidate_identity_unverified")
    if candidate["dependency_inventory"] != "verified":
        blockers.append("dependency_inventory_mismatch")
    # These cannot be elevated by caller-provided assertions or mock results.
    blockers.extend([
        "dependency_artifact_and_python_integrity_unverified",
        "complete_system_python_startup_hook_chain_unverified",
        "candidate_event_plugins_and_flow_daemon_not_contained",
        "candidate_mount_network_and_api_boundary_not_implemented",
        "candidate_stop_and_endpoint_ownership_not_verified",
    ])
    result: dict[str, Any] = {
        "status": "blocked", "runtime_allowed": False, "candidate_started": False,
        "layout": "verified" if layout_valid else "blocked",
        "candidate": candidate, "blockers": blockers,
        "health": "not_attempted", "cleanup": "no_candidate_process_created",
    }
    if layout_valid:
        try:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            fd = os.open(directory / "logs", flags)
            try:
                out = os.open("preflight-report.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL
                              | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
                with os.fdopen(out, "w", encoding="utf-8") as stream:
                    json.dump(result, stream, sort_keys=True, separators=(",", ":"))
                    stream.write("\n")
            finally:
                os.close(fd)
        except OSError:
            result["blockers"].append("sanitized_report_write_failed")
    return result
