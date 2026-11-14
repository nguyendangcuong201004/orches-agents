"""Validate the pinned candidate startup side-effect inventory."""
from __future__ import annotations

from typing import Any

from ..controller import load_json
from ..preflight import PROJECT, REVISION

INVENTORY = PROJECT / "config/candidate-startup-inventory.json"
COMPONENTS = {
    "server_lock", "otel", "database", "memory_reconciliation", "seed_default_skills",
    "plugin_registry", "plugin:claude_code_memory", "plugin:codex_memory",
    "plugin:kiro_cli_memory", "plugin:event_log_publisher", "plugin:mcp_apps",
    "flow_daemon", "status_monitor", "log_writer", "inbox_service",
    "opencode_inbox_poller", "inbox_reconciliation", "ephemeral_sweep",
    "workflow_retention", "cleanup_old_data", "backend_tmux",
}
FIELDS = {
    "name", "phase", "before_http", "imports_executable_code", "filesystem_writes",
    "subprocess", "network", "database_writes", "background_task", "can_launch_agents",
    "shutdown", "supported_disable", "containment",
}
# Components that may create agent-capable processes if given live data.
HIGH_RISK = {"flow_daemon"}


def load() -> dict[str, Any]:
    data = load_json(INVENTORY.read_text(encoding="utf-8"))
    if not valid(data):
        raise ValueError("invalid startup inventory")
    return data  # type: ignore[no-any-return]


def valid(data: Any) -> bool:
    if not isinstance(data, dict) or set(data) != {
        "schema_version", "candidate_revision", "source_reference",
        "http_listening_starts_after", "disable_controls", "components",
    }:
        return False
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        return False
    if data["candidate_revision"] != REVISION:
        return False
    if not isinstance(data["source_reference"], str) or not data["source_reference"]:
        return False
    if "uvicorn" not in data["http_listening_starts_after"].lower():
        return False
    if not isinstance(data["disable_controls"], dict) or not data["disable_controls"]:
        return False
    components = data["components"]
    if not isinstance(components, list) or len(components) != len(COMPONENTS):
        return False
    names = set()
    for component in components:
        if not isinstance(component, dict) or set(component) != FIELDS:
            return False
        if not isinstance(component["name"], str) or component["name"] in names:
            return False
        names.add(component["name"])
        if type(component["before_http"]) is not bool:
            return False
        if type(component["imports_executable_code"]) is not bool:
            return False
        if type(component["background_task"]) not in (bool, str):
            return False
        if type(component["can_launch_agents"]) is not bool:
            return False
        if not isinstance(component["supported_disable"], str) or not component["supported_disable"]:
            return False
        if not isinstance(component["containment"], str) or not component["containment"]:
            return False
    return names == COMPONENTS


def plugin_policy(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Derive the startup decision from the inventory, not from assertions."""
    inventory = load() if data is None else data
    plugin_names = sorted(c["name"].removeprefix("plugin:")
                          for c in inventory["components"] if c["name"].startswith("plugin:"))
    return {
        "plugins": plugin_names,
        "plugins_allowlisted": plugin_names == sorted({
            "claude_code_memory", "codex_memory", "event_log_publisher",
            "kiro_cli_memory", "mcp_apps",
        }),
        "high_risk_components": sorted(HIGH_RISK),
        "no_global_disable": all(
            "none" in c["supported_disable"] for c in inventory["components"]
            if c["name"] in {"plugin_registry", "flow_daemon"}
        ),
        "requires_os_boundary": True,
    }
