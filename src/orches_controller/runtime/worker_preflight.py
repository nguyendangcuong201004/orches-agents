"""Offline, non-inferencing OpenCode Worker preflight assessment."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .worker_runtime import (
    DEFAULT_REQUEST_BUDGET,
    DEFAULT_TIMEOUT_SECONDS,
    MANAGED_CONFIG,
    OPENCODE_EXECUTABLE,
    WORKER_MODEL,
    WORKER_VARIANT,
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
)


def _status(value: str) -> dict[str, Any]:
    return {"status": value, "scope": "offline_inspection", "limitation": None}


def _inspect_managed_config() -> tuple[dict[str, Any], list[str]]:
    blockers: list[str] = []
    try:
        data = json.loads(MANAGED_CONFIG.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}, ["managed_worker_configuration_unreadable"]
    if not isinstance(data, dict):
        return {}, ["managed_worker_configuration_invalid"]
    if data.get("model") != WORKER_MODEL:
        blockers.append("managed_worker_model_mismatch")
    variant = str(data.get("model", "")).rsplit("#", 1)[-1]
    if variant != WORKER_VARIANT:
        blockers.append("managed_worker_variant_mismatch")
    if data.get("provider") not in (None, "opencode_cli"):
        blockers.append("managed_worker_provider_mismatch")
    if "fallback" in data or "disabled_providers" in data:
        # Fallback is not configured; explicit fallback keys are rejected.
        if data.get("fallback") not in (None, False):
            blockers.append("managed_worker_fallback_configured")
    mcp = data.get("mcp", {})
    plugins = data.get("plugin", [])
    if mcp:
        blockers.append("managed_worker_unexpected_mcp_server")
    if plugins:
        blockers.append("managed_worker_unexpected_plugin")
    if not isinstance(mcp, dict) or not isinstance(plugins, list):
        blockers.append("managed_worker_mcp_plugin_schema_invalid")
    permissions = data.get("permission", {})
    if not isinstance(permissions, dict):
        blockers.append("managed_worker_permission_schema_invalid")
    else:
        denied = {key for key, value in permissions.items() if value == "deny"}
        if "bash" not in denied or "webfetch" not in denied:
            blockers.append("managed_worker_shell_or_network_not_denied")
    return data, blockers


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

    managed, managed_blockers = _inspect_managed_config()
    blockers.extend(managed_blockers)
    evidence["managed_config_digest"] = digest(managed) if managed else None
    if managed and not managed_blockers:
        # Static project checks do not validate the installed CLI's schema or
        # effective configuration inheritance.
        checks["managed_configuration_validity"] = _status("unverified")
        checks["model_pin"] = _status("verified")

    executable_ok, executable_identity, executable_blockers = _executable_identity(OPENCODE_EXECUTABLE)
    blockers.extend(executable_blockers)
    evidence["opencode_executable_identity"] = executable_identity
    if executable_ok and not executable_blockers:
        # A locally measured hash is not a trusted identity pin.
        checks["opencode_executable_identity"] = _status("unverified")
        checks["opencode_executable_exists"] = _status("verified")
        checks["opencode_local_digest"] = _status("verified")

    contract_blockers = _offline_cli_contract()
    blockers.extend(contract_blockers)
    # Help text, even when safely obtained, does not prove effective behavior.

    # Config-level permission intent is visible; effective tool isolation is not
    # proven without executing a session, which this command never does.
    checks["tool_permission_verification"] = _status("unverified")
    checks["mcp_plugin_hook_isolation"] = _status("unverified")
    checks["filesystem_execution_prerequisites"] = _status("unverified")
    checks["process_isolation"] = _status("unverified")
    checks["synthetic_ipc_integrity"] = _status("unverified")
    checks["real_provider_transport_readiness"] = _status("blocked")
    checks["real_provider_authentication"] = _status("blocked")
    checks["one_use_human_authorization"] = _status("blocked")
    checks["durable_authorization_ledger"] = _status("unverified")
    checks["cost_and_quota_enforcement"] = _status("blocked")
    checks["stop_recovery_readiness"] = _status("unverified")
    checks["first_run_plugin_behavior"] = _status("blocked")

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


GIT_OPERATIONS_SPEC = ("read", "commit")


__all__ = [
    "CHECKS",
    "worker_preflight",
    "build_worker_spec",
]
