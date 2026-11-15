"""Static requirements for a future Worker, not an isolation implementation."""
from __future__ import annotations

from typing import Any


def hermetic_contract() -> dict[str, Any]:
    return {
        "home": "disposable-private",
        "xdg_config": "disposable-private",
        "xdg_data": "disposable-private",
        "xdg_cache": "disposable-private",
        "temporary_directory": "disposable-private",
        "workspace": "single-approved-workspace-mount",
        "executable": "identity-pinned-read-only-mount",
        "runtime_dependencies": "reviewed-pinned-read-only-mounts",
        "managed_configuration": "project-owned-read-only-mount",
        "network": "private-namespace-deny-direct-egress",
        "ipc": "fixed-allowlisted-protocol-only",
        "file_descriptors": ["stdin", "stdout", "stderr", "approved-ipc"],
        "environment_allowlist": ["HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                                  "XDG_CACHE_HOME", "TMPDIR", "PATH", "LANG"],
        "plugin_mcp_hooks": "deny-inherited-and-unapproved",
        "project_instructions": "reviewed-immutable-no-unapproved-overrides",
        "credentials": "operator-provisioned-provider-scoped-only",
        "supervision": "verified-owned-descendants-and-bounded-stop-required",
        "excluded": ["personal-opencode", "personal-codex", "personal-credentials",
                     "ssh-keys", "gnupg-home", "other-repositories",
                     "host-cao-sockets", "unrestricted-internet"],
    }


def validate_hermetic_contract(value: Any) -> bool:
    """Validate a proposal's exact static requirements, not host enforcement."""
    return isinstance(value, dict) and value == hermetic_contract()
