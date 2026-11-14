"""Pinned, deny-by-default synthetic Reviewer configuration."""
from __future__ import annotations

from typing import Any

from ..controller import digest, load_json
from ..preflight import PROJECT

EXPECTED: dict[str, Any] = {
    "schema_version": 1, "provider": "codex", "model": "gpt-6.1-terra",
    "reasoning": "xhigh", "security_profile": "orches_reviewer",
    "sandbox": "read-only", "network": "no_egress", "tool_grants": ["fs_read", "fs_list"],
    "mcp_servers": [], "plugins": [], "hooks": [], "apps": [], "delegation": False,
    "launch_overrides": [], "runtime_allowed": False,
}
LAYER = 'sandbox_mode = "read-only"\napproval_policy = "never"\nweb_search = "disabled"\n'


def load_policy() -> dict[str, Any]:
    data = load_json((PROJECT / "config/reviewer-isolation-policy.json").read_text(encoding="utf-8"))
    if not valid_policy(data):
        raise ValueError("invalid reviewer policy")
    return data  # type: ignore[no-any-return]


def valid_policy(data: Any) -> bool:
    # bool and integer compare equal in Python: require exact scalar types as well.
    return (isinstance(data, dict) and data == EXPECTED
            and type(data["schema_version"]) is int
            and data["delegation"] is False and data["runtime_allowed"] is False)


def inspect_synthetic(home_files: dict[str, str], project_files: dict[str, str],
                      args: list[str], role_policy: Any) -> bool:
    """Reject any unexpected fixture; not a complete Codex capability enumerator."""
    return (
        valid_policy(role_policy)
        and home_files == {"config.toml": "", "orches_reviewer.config.toml": LAYER}
        and project_files == {}
        and args == ["--profile", "orches_reviewer", "--model", "gpt-6.1-terra",
                     "-c", 'model_reasoning_effort="xhigh"']
    )


def policy_digest() -> str:
    return digest(load_policy())
