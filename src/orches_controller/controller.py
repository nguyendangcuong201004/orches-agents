"""Deterministic admission checks for untrusted, JSON-shaped requests.

Mock approvals deliberately have no authority outside this dry-run module.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

FIELDS = frozenset({
    "schema_version", "task_id", "approved_plan_ref", "target_repository",
    "target_base_revision", "review_revision", "role", "profile", "allowed_file_scope",
    "required_checks", "provider", "model", "reasoning", "security_profile",
    "tool_grants", "delegation_grants", "mcp_servers", "plugins",
    "execution_authorization", "retry_limit", "previous_provider_error",
})
ROLE_FIELDS = frozenset({
    "profile", "provider", "model", "reasoning", "security_profile",
    "tool_grants", "delegation_grants", "mcp_servers", "plugins",
})
ROLES = frozenset({"supervisor", "planner", "worker", "reviewer"})
PINNED = {
    "supervisor": ("supervisor_controller", "codex", "gpt-6.1-terra", "medium", "orches_supervisor"),
    "planner": ("planner", "codex", "gpt-6.1-terra", "xhigh", "orches_planner"),
    "worker": ("worker", "opencode_cli", "opencode/deepseek-v4.1-flash-free#max", "max", None),
    "reviewer": ("reviewer", "codex", "gpt-6.1-terra", "xhigh", "orches_reviewer"),
}
LIST_FIELDS = frozenset({"tool_grants", "delegation_grants", "mcp_servers", "plugins"})
REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
CHECK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def load_json(text: str) -> Any:
    """Reject ambiguous duplicate keys and nonstandard JSON constants."""
    if len(text) > 100_000:
        raise ValueError("JSON exceeds size limit")
    def reject_constant(_: str) -> None:
        raise ValueError("nonstandard JSON constant")
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=reject_constant)


def digest(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _strings(value: Any, *, nonempty: bool = False) -> bool:
    return (isinstance(value, list) and (bool(value) or not nonempty)
            and len(value) <= 100
            and all(isinstance(item, str) and 0 < len(item) <= 256 for item in value)
            and len(value) == len(set(value)))


def _scope(value: str) -> bool:
    path = PurePosixPath(value)
    return (not path.is_absolute() and value == str(path)
            and all(part not in (".", "..") for part in value.split("/"))
            and all(re.fullmatch(r"[A-Za-z0-9._-]+", part) for part in value.split("/")))


def _valid_policy(policy: Any) -> bool:
    if not isinstance(policy, dict) or set(policy) != {"schema_version", "roles"}:
        return False
    roles = policy["roles"]
    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        return False
    if not isinstance(roles, dict) or set(roles) != ROLES:
        return False
    for name, rule in roles.items():
        if not isinstance(rule, dict) or set(rule) != ROLE_FIELDS:
            return False
        if tuple(rule[key] for key in ("profile", "provider", "model", "reasoning",
                                       "security_profile")) != PINNED[name]:
            return False
        for key in ("profile", "provider", "model", "reasoning"):
            if not isinstance(rule[key], str) or not rule[key] or len(rule[key]) > 256:
                return False
        if rule["security_profile"] is not None and (
            not isinstance(rule["security_profile"], str)
            or not IDENTIFIER.fullmatch(rule["security_profile"])
        ):
            return False
        if any(not _strings(rule[key]) for key in LIST_FIELDS):
            return False
        # This version supports no server or plugin, including for Supervisor.
        if rule["mcp_servers"] or rule["plugins"]:
            return False
        permitted = {"fs_read", "fs_list"} if name != "worker" else {"fs_*", "execute_bash"}
        if set(rule["tool_grants"]) != permitted or set(rule["delegation_grants"]) != permitted:
            return False
    return True


@dataclass(frozen=True)
class MockApproval:
    """Test-only simulated approval of exact inputs, never a credential."""

    manifest_sha256: str
    policy_sha256: str
    approved_revision: str


def mock_approval(manifest: dict[str, Any], policy: dict[str, Any],
                  approved_revision: str) -> MockApproval:
    return MockApproval(digest(manifest), digest(policy), approved_revision)


def evaluate(manifest: Any, policy: Any, approval: MockApproval | None = None) -> dict[str, Any]:
    """Return sanitized dry-run decision. Never execute, access Git, or call a provider."""
    reasons: list[str] = []
    manifest_hash = None
    policy_hash = None
    try:
        manifest_hash = digest(manifest)
        policy_hash = digest(policy)
    except (TypeError, ValueError, OverflowError, RecursionError):
        reasons.append("invalid_json_value")

    if not _valid_policy(policy):
        reasons.append("invalid_policy")
    valid_shape = isinstance(manifest, dict) and set(manifest) == FIELDS
    if not valid_shape:
        reasons.append("invalid_manifest_fields")
    else:
        if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
            reasons.append("invalid_schema_version")
        for key in ("task_id", "approved_plan_ref"):
            if not isinstance(manifest[key], str) or not IDENTIFIER.fullmatch(manifest[key]):
                reasons.append("invalid_" + key)
        repo = manifest["target_repository"]
        if (not isinstance(repo, str) or len(repo) > 1024 or not repo.startswith("/")
                or repo != str(PurePosixPath(repo)) or any(
                    part in (".", "..") for part in repo.split("/")
                ) or any(ord(char) < 32 for char in repo)):
            reasons.append("invalid_target_repository")
        rev = manifest["target_base_revision"]
        if not isinstance(rev, str) or not REVISION.fullmatch(rev):
            reasons.append("invalid_target_revision")
        scope = manifest["allowed_file_scope"]
        if not _strings(scope, nonempty=True) or not all(_scope(item) for item in scope):
            reasons.append("invalid_file_scope")
        checks = manifest["required_checks"]
        if not _strings(checks, nonempty=True) or not all(CHECK.fullmatch(item) for item in checks):
            reasons.append("invalid_required_checks")
        if manifest["execution_authorization"] != "requested":
            reasons.append("invalid_authorization_state")
        if type(manifest["retry_limit"]) is not int or not 0 <= manifest["retry_limit"] <= 3:
            reasons.append("invalid_retry_limit")
        if manifest["previous_provider_error"] not in ("none", "rate_limit"):
            reasons.append("invalid_provider_error")
        elif manifest["previous_provider_error"] == "rate_limit":
            reasons.append("rate_limit_stop")

        role = manifest["role"]
        if not isinstance(role, str) or role not in ROLES:
            reasons.append("unknown_role")
        elif _valid_policy(policy):
            rule = policy["roles"][role]
            for key in sorted(ROLE_FIELDS):
                value = manifest[key]
                if key in LIST_FIELDS:
                    if not _strings(value) or set(value) != set(rule[key]):
                        reasons.append("unexpected_" + key)
                elif value != rule[key]:
                    reasons.append("unexpected_" + key)
        review_rev = manifest["review_revision"]
        if role == "reviewer":
            if not isinstance(review_rev, str) or not REVISION.fullmatch(review_rev):
                reasons.append("invalid_review_revision")
        elif review_rev is not None:
            reasons.append("unexpected_review_revision")

    if not isinstance(approval, MockApproval):
        reasons.append("mock_approval_missing")
    elif valid_shape:
        if approval.manifest_sha256 != manifest_hash or approval.policy_sha256 != policy_hash:
            reasons.append("mock_approval_mismatch")
        if approval.approved_revision != manifest["target_base_revision"]:
            reasons.append("approved_revision_mismatch")

    accepted = not reasons
    role_policy = policy["roles"][manifest["role"]] if accepted else {}
    # Only emit validated role/policy values, never free-form request content.
    return {
        "decision": "accepted_dry_run" if accepted else "rejected",
        "runtime_allowed": False,
        "reasons": reasons,
        "plan": {
            "mode": "dry_run_only",
            "adapter": "independent_reviewer_design" if accepted and manifest["role"] == "reviewer"
                       else "cao_adapter_design" if accepted else None,
            "role": manifest["role"] if accepted else None,
            "profile": role_policy.get("profile"),
            "provider": role_policy.get("provider"),
            "model": role_policy.get("model"),
            "reasoning": role_policy.get("reasoning"),
            "security_profile": role_policy.get("security_profile"),
            "effective_configuration_verified": False,
            "runtime_blockers": ["no_execution_adapter", "no_real_authorization",
                                 "effective_configuration_unverified"],
        },
        "audit": {
            "manifest_sha256": manifest_hash,
            "policy_sha256": policy_hash,
            "authorization": "mock_only" if isinstance(approval, MockApproval) else "none",
        },
    }
