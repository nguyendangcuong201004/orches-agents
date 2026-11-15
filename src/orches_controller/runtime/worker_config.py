"""Strict project policy for a proposed OpenCode configuration, not a CLI schema."""
from __future__ import annotations

import json
from typing import Any

from .worker_runtime import WORKER_MODEL

PERMISSIONS = {"edit": "allow", "write": "allow", "bash": "deny",
               "task": "deny", "webfetch": "deny"}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def validate_managed_config(text: str) -> tuple[dict[str, Any], list[str]]:
    """Parse and apply a closed project policy; never assert CLI compatibility."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("constant")))
    except (ValueError, TypeError, RecursionError):
        return {}, ["managed_worker_invalid_json"]
    if not isinstance(data, dict):
        return {}, ["managed_worker_configuration_invalid"]
    errors: list[str] = []
    if set(data) != {"model", "agent", "permission", "mcp", "plugin"}:
        errors.append("managed_worker_fields_mismatch")
    if data.get("model") != WORKER_MODEL:
        errors.append("managed_worker_model_mismatch")
    if data.get("agent") != "build":
        errors.append("managed_worker_agent_mismatch")
    if not isinstance(data.get("mcp"), dict):
        errors.append("managed_worker_mcp_plugin_schema_invalid")
    elif data["mcp"]:
        errors.append("managed_worker_unexpected_mcp_server")
    if not isinstance(data.get("plugin"), list):
        errors.append("managed_worker_mcp_plugin_schema_invalid")
    elif data["plugin"]:
        errors.append("managed_worker_unexpected_plugin")
    permissions = data.get("permission")
    if not isinstance(permissions, dict):
        errors.append("managed_worker_permission_schema_invalid")
    else:
        if permissions.get("bash") != "deny" or permissions.get("webfetch") != "deny":
            errors.append("managed_worker_shell_or_network_not_denied")
        if permissions != PERMISSIONS:
            errors.append("managed_worker_permission_policy_mismatch")
    return data, sorted(set(errors))


def configuration_dimensions(text: str) -> dict[str, str]:
    """Explicitly separate proposed policy from unsupported runtime claims."""
    _, errors = validate_managed_config(text)
    return {
        "project_policy_validity": "blocked" if errors else "verified",
        "installed_cli_schema_validity": "unverified",
        "effective_runtime_permissions": "unverified",
        "configuration_inheritance": "unverified",
        "model_identifier_compatibility": "unverified",
    }
