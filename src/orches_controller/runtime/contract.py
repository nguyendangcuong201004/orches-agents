"""Exact versioned runtime contract; data validation is not an OS boundary."""
from __future__ import annotations

from typing import Any

from ..controller import _valid_policy, digest, load_json
from ..preflight import PROJECT, REVISION, WHEEL_HASH

POLICY_SHA256 = "b2c7f7999dc97af1ce8f606cc87687bbfd8d00ea149e362f392cae4bf8d15d04"
EXPECTED: dict[str, Any] = {
    "schema_version": 1,
    "admission_policy_sha256": POLICY_SHA256,
    "candidate": {
        "origin": "https://github.com/awslabs/cli-agent-orchestrator.git",
        "revision": REVISION, "wheel_sha256": WHEEL_HASH,
        "python": "candidate-venv-python-3.13", "executables": ["candidate-cao-server"],
    },
    "roles": {
        "supervisor": ["supervisor_controller", "codex", "gpt-6.1-terra", "medium"],
        "planner": ["planner", "codex", "gpt-6.1-terra", "xhigh"],
        "worker": ["worker", "opencode_cli", "opencode/deepseek-v4.1-flash-free#max", "max"],
        "reviewer": ["reviewer", "codex", "gpt-6.1-terra", "xhigh"],
    },
    "environment": {
        "home_xdg_codex": "dedicated-owner-only-per-role",
        "cao_home": "dedicated-evaluation-only", "tmux": "private-owned-socket",
        "workspace": "disposable-revision-bound", "reviewer_layer": "orches_reviewer",
        "reviewer_sandbox": "read-only",
    },
    "security": {
        "network": "private-no-egress", "mcp": "deny-unless-independently-verified",
        "plugins": "deny-unless-independently-verified",
        "authentication": "separate-operator-provisioning-required",
        "caller_overrides": False, "live_execution": False,
    },
    "budget": {"role_sequence": ["planner", "worker", "reviewer"], "max_total_calls": 3,
               "max_calls_per_role": 1, "retries": 0, "fallback": False},
    "recovery": "owned-processes-only-preserve-evidence",
}


def valid_contract(value: Any, admission_policy: Any) -> bool:
    try:
        return (_valid_policy(admission_policy) and digest(admission_policy) == POLICY_SHA256
                and digest(value) == digest(EXPECTED))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False


def load_contract() -> Any:
    return load_json((PROJECT / "config/runtime-contract.json").read_text(encoding="utf-8"))
