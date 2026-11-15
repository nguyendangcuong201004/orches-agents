"""Offline, non-inferencing OpenCode Worker preflight assessment."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from .worker_config import validate_managed_config
from .containment_capabilities import inspect_local_capabilities
from .worker_contract import hermetic_contract, validate_hermetic_contract

from .worker_runtime import (
    DEFAULT_REQUEST_BUDGET,
    DEFAULT_TIMEOUT_SECONDS,
    MANAGED_CONFIG,
    OPENCODE_EXECUTABLE,
    WORKER_MODEL,
    WORKER_VARIANT,
    GIT_OPERATIONS,
    WorkerRuntimeSpec,
    digest,
)

CHECKS = (
    "opencode_executable_identity",
    "opencode_executable_exists",
    "opencode_local_digest",
    "opencode_version_compatibility",
    "opencode_trusted_provenance",
    "effective_configuration_inheritance",
    "durable_authorization_ledger",
    "offline_cli_compatibility",
    "managed_configuration_validity",
    "model_pin",
    "tool_permission_verification",
    "mcp_plugin_hook_isolation",
    "filesystem_execution_prerequisites",
    "process_isolation",
    "synthetic_ipc_integrity",
    "real_provider_transport_readiness",
    "real_provider_authentication",
    "one_use_human_authorization",
    "cost_and_quota_enforcement",
    "stop_recovery_readiness",
    "first_run_plugin_behavior",
    "project_policy_validity", "installed_cli_schema_validity",
    "effective_runtime_permissions", "configuration_inheritance",
    "model_identifier_compatibility", "hermetic_filesystem_contract",
    "hermetic_environment_contract", "process_ownership", "request_accounting",
    "cost_enforcement", "authentication_isolation", "durable_operator_approval",
    "synthetic_evaluation_ownership", "namespace_launcher_ownership",
    "synthetic_descendant_termination", "process_group_escape_prevention",
    "real_opencode_supervision",
    "process_container_availability", "cgroup_delegation",
    "launcher_race_protection", "fresh_interpreter_startup",
    "approval_request_integrity", "offline_approval_binding", "offline_ledger_atomicity",
    "offline_ledger_persistence", "operator_identity_verification", "issuer_trust_boundary",
    "approval_database_access_protection", "real_launch_authorization", "request_budget_enforcement",
)


def _status(value: str) -> dict[str, Any]:
    return {"status": value, "scope": "offline_inspection", "evidence": "none",
            "reason": "not_established" if value != "verified" else None}


def _inspect_managed_config() -> tuple[dict[str, Any], list[str]]:
    try:
        text = MANAGED_CONFIG.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}, ["managed_worker_configuration_unreadable"]
    return validate_managed_config(text)


def parse_opencode_version(output: str) -> str | None:
    """Parse an entire version response, not an arbitrary matching substring."""
    match = re.fullmatch(r"(?:opencode v)?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", output.strip())
    return ".".join(match.groups()) if match else None


def _executable_identity(path: Path) -> tuple[bool, str | None, list[str]]:
    blockers: list[str] = []
    if path.is_symlink() or not path.is_file():
        return False, None, ["opencode_executable_unavailable"]
    if path.resolve(strict=True) != path:
        return False, None, ["opencode_executable_untrusted_path"]
    try:
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False, None, ["opencode_executable_introspection_failed"]
    identity = f"{path}:{sha}"
    return True, identity, blockers


def _offline_cli_contract() -> list[str]:
    # No execution without an independently verified filesystem and network boundary.
    return ["hermetic_cli_inspection_not_available"]


def worker_preflight() -> dict[str, Any]:
    """Inspect the installed OpenCode runtime offline; never launch inference."""
    checks: dict[str, dict[str, str]] = {key: _status("unverified") for key in CHECKS}
    blockers: list[str] = []
    evidence: dict[str, Any] = {}
    for key in ("approval_request_integrity", "offline_approval_binding",
                "offline_ledger_atomicity", "offline_ledger_persistence"):
        checks[key] = {"status": "unverified", "scope": "current_preflight",
                       "evidence": "none", "reason": "fixture_tests_not_run_by_preflight"}
    for key in ("operator_identity_verification", "issuer_trust_boundary",
                "approval_database_access_protection", "real_launch_authorization",
                "request_budget_enforcement"):
        checks[key] = {"status": "blocked", "scope": "live_worker",
                       "evidence": "none", "reason": "independent_trust_or_enforcement_not_established"}
    capabilities = inspect_local_capabilities()
    evidence["process_container_capabilities"] = capabilities
    for key, reason in (
        ("process_container_availability", "no_verified_owned_process_container"),
        ("cgroup_delegation", "delegation_not_independently_verified"),
        ("launcher_race_protection", "pre_execution_container_membership_not_established"),
        ("fresh_interpreter_startup", "existing_supervisor_uses_fork"),
    ):
        checks[key] = {"status": "blocked", "scope": "offline_readiness",
                       "evidence": "read_only_capability_metadata", "reason": reason}

    managed, managed_blockers = _inspect_managed_config()
    blockers.extend(managed_blockers)
    evidence["managed_config_digest"] = digest(managed) if managed else None
    if managed and not managed_blockers:
        # Static project checks do not validate the installed CLI's schema or
        # effective configuration inheritance.
        checks["managed_configuration_validity"] = _status("verified")
        checks["project_policy_validity"] = _status("verified")
        checks["model_pin"] = _status("verified")

    executable_ok, executable_identity, executable_blockers = _executable_identity(OPENCODE_EXECUTABLE)
    blockers.extend(executable_blockers)
    evidence["opencode_executable_identity"] = executable_identity
    if executable_ok and not executable_blockers:
        # A locally measured hash is not a trusted identity pin.
        checks["opencode_executable_identity"] = _status("unverified")
        checks["opencode_executable_exists"] = _status("verified")
        checks["opencode_local_digest"] = _status("verified")
    elif executable_blockers:
        checks["opencode_local_digest"] = {
            "status": "blocked", "scope": "configured_executable_file",
            "evidence": "none", "reason": executable_blockers[0],
        }
        if "opencode_executable_unavailable" in executable_blockers:
            checks["opencode_executable_exists"] = {
                "status": "blocked", "scope": "configured_executable_file",
                "evidence": "none", "reason": "configured_regular_executable_not_found",
            }

    if managed_blockers:
        checks["project_policy_validity"] = _status("blocked")
        checks["managed_configuration_validity"] = _status("blocked")
        for key in ("project_policy_validity", "managed_configuration_validity"):
            checks[key]["reason"] = ",".join(managed_blockers)
        if "managed_worker_model_mismatch" in managed_blockers:
            checks["model_pin"] = {"status": "blocked", "scope": "project_configuration_only",
                                   "evidence": "project_config", "reason": "configured_model_mismatch"}
    if validate_hermetic_contract(hermetic_contract()):
        for key in ("hermetic_filesystem_contract", "hermetic_environment_contract"):
            checks[key] = {"status": "verified", "scope": "static_contract_only",
                           "evidence": "project_contract", "reason": None}
    checks["process_ownership"] = {"status": "blocked", "scope": "synthetic_supervision",
        "evidence": "separate_launcher_session", "reason": "launcher_pid_may_be_unreported_during_blocked_popen"}
    checks["process_isolation"] = checks["process_ownership"].copy()
    for key, status, reason in (
        ("synthetic_evaluation_ownership", "unverified", "current_preflight_does_not_run_supervision_test"),
        ("namespace_launcher_ownership", "blocked", "launcher_pid_may_be_unreported_during_blocked_popen"),
        ("synthetic_descendant_termination", "blocked", "direct_child_exit_does_not_prove_descendant_exit"),
        ("process_group_escape_prevention", "blocked", "descendants_can_create_a_separate_session"),
        ("real_opencode_supervision", "blocked", "untrusted_process_tree_supervision_not_established"),
    ):
        checks[key] = {"status": status, "scope": "offline_readiness",
                       "evidence": "none", "reason": reason}
    checks["installed_cli_schema_validity"]["reason"] = "version_matched_authoritative_schema_unavailable"
    checks["model_identifier_compatibility"]["reason"] = "cli_variant_interpretation_not_verified"
    checks["configuration_inheritance"]["reason"] = "effective_configuration_not_inspected"
    for key in ("request_accounting", "cost_enforcement", "authentication_isolation", "durable_operator_approval"):
        checks[key] = {"status": "blocked", "scope": "live_worker", "evidence": "none",
                       "reason": "live_control_not_established"}
    contract_blockers = _offline_cli_contract()
    blockers.extend(contract_blockers)
    # Help text, even when safely obtained, does not prove effective behavior.

    # Config-level permission intent is visible; effective tool isolation is not
    # proven without executing a session, which this command never does.
    checks["tool_permission_verification"] = _status("unverified")
    checks["mcp_plugin_hook_isolation"] = _status("unverified")
    checks["filesystem_execution_prerequisites"] = _status("unverified")
    checks["synthetic_ipc_integrity"] = _status("unverified")
    checks["real_provider_transport_readiness"] = _status("blocked")
    checks["real_provider_authentication"] = _status("blocked")
    checks["one_use_human_authorization"] = _status("blocked")
    checks["durable_authorization_ledger"] = _status("unverified")
    checks["cost_and_quota_enforcement"] = _status("blocked")
    checks["stop_recovery_readiness"] = _status("unverified")
    checks["first_run_plugin_behavior"] = _status("blocked")

    reasons = {
        "opencode_executable_identity": "local_hash_is_not_a_trusted_identity_pin",
        "opencode_version_compatibility": "historical_version_not_currently_verified",
        "opencode_trusted_provenance": "no_independent_artifact_attestation",
        "effective_configuration_inheritance": "configuration_layers_not_inspected",
        "durable_authorization_ledger": "offline_ledger_is_not_a_trusted_live_approval_service",
        "offline_cli_compatibility": "version_matched_cli_contract_not_established",
        "tool_permission_verification": "effective_agent_permissions_not_observed",
        "mcp_plugin_hook_isolation": "runtime_discovery_and_inheritance_not_observed",
        "filesystem_execution_prerequisites": "real_executable_mounts_and_dependencies_not_tested",
        "synthetic_ipc_integrity": "current_preflight_does_not_run_synthetic_ipc",
        "real_provider_transport_readiness": "synthetic_ipc_is_not_provider_https_transport",
        "real_provider_authentication": "scoped_provider_authentication_not_established",
        "one_use_human_authorization": "trusted_live_operator_approval_not_established",
        "cost_and_quota_enforcement": "provider_usage_and_hard_cost_controls_not_established",
        "stop_recovery_readiness": "real_worker_stop_and_recovery_not_tested",
        "first_run_plugin_behavior": "first_run_plugin_initialization_not_observed",
        "effective_runtime_permissions": "actual_agent_permission_merging_not_observed",
        "request_accounting": "provider_requests_not_counted_or_enforced",
        "cost_enforcement": "provider_cost_control_not_implemented",
        "authentication_isolation": "credential_boundary_not_verified",
        "durable_operator_approval": "trusted_operator_issuance_and_consumption_not_verified",
    }
    for key, item in checks.items():
        if item["status"] != "verified" and key in reasons:
            item["reason"] = reasons[key]
        if item["status"] == "verified" and item["evidence"] == "none":
            item["evidence"] = "local_static_inspection"
        elif item["status"] == "unverified" and item["reason"] == "not_established":
            item["reason"] = key + "_not_established"
        elif item["status"] == "blocked" and item["reason"] == "not_established":
            item["reason"] = key + "_blocked"
    blockers.append("launcher_ownership_unverified")
    return {
        "status": "blocked",
        "runtime_allowed": False,
        "actual_model_calls": 0,
        "provider_processes_started": 0,
        "agent_sessions_created": 0,
        "checks": checks,
        "blockers": sorted(set(blockers)) or ["live_worker_not_authorized"],
        "evidence": evidence,
    }


def build_worker_spec(
    *,
    task_manifest_sha256: str,
    workspace_revision: str,
    workspace_identity: str,
    network_policy_digest: str,
    authentication_scope: str,
) -> WorkerRuntimeSpec:
    """Build a validated non-executing Worker runtime binding."""
    managed, managed_blockers = _inspect_managed_config()
    if managed_blockers:
        raise ValueError("managed worker configuration invalid")
    executable_ok, executable_identity, executable_blockers = _executable_identity(
        OPENCODE_EXECUTABLE)
    if not executable_ok or executable_blockers or executable_identity is None:
        raise ValueError("opencode executable unverified")
    spec = WorkerRuntimeSpec(
        task_manifest_sha256=task_manifest_sha256,
        workspace_revision=workspace_revision,
        workspace_identity=workspace_identity,
        worker_executable_identity=executable_identity,
        managed_config_sha256=digest(managed),
        model=WORKER_MODEL,
        reasoning_variant=WORKER_VARIANT,
        network_policy_digest=network_policy_digest,
        authentication_scope=authentication_scope,
        execution_timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        request_budget=DEFAULT_REQUEST_BUDGET,
        git_operations=GIT_OPERATIONS_SPEC,
    )
    spec.validate()
    return spec


GIT_OPERATIONS_SPEC = GIT_OPERATIONS


__all__ = [
    "CHECKS",
    "worker_preflight",
    "build_worker_spec",
]
