"""Offline approval fixtures. Nothing in this module authorizes execution."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import asdict, dataclass, fields
from pathlib import PurePosixPath
from typing import Any

from .worker_runtime import WORKER_MODEL, WORKER_PROVIDER, WORKER_VARIANT


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


@dataclass(frozen=True)
class ApprovalRequest:
    request_id: str
    task_id: str
    manifest_digest: str
    workspace_identity: str
    workspace_revision: str
    runtime_policy_digest: str
    runtime_contract_digest: str
    executable_identity: str
    executable_digest: str
    managed_config_digest: str
    provider: str
    model: str
    variant: str
    tool_permissions: tuple[str, ...]
    duration_seconds: int
    request_budget: int
    retry_policy: str
    fallback_policy: str
    expires_at: int
    schema_version: int = 1
    network_policy_digest: str | None = None
    authentication_scope: str | None = None
    git_operations: tuple[str, ...] | None = None

    @classmethod
    def from_json(cls, text: str) -> ApprovalRequest:
        try:
            obj = json.loads(text, object_pairs_hook=_unique,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid constant")))
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("invalid request JSON") from exc
        new_fields = {"schema_version", "network_policy_digest", "authentication_scope", "git_operations"}
        legacy_fields = {f.name for f in fields(cls)} - new_fields
        if not isinstance(obj, dict) or set(obj) not in (legacy_fields, legacy_fields | new_fields):
            raise ValueError("request fields mismatch")
        if not isinstance(obj["tool_permissions"], list):
            raise ValueError("invalid permissions")
        obj["tool_permissions"] = tuple(obj["tool_permissions"])
        if obj.get("git_operations") is not None:
            if not isinstance(obj["git_operations"], list):
                raise ValueError("invalid git operations")
            obj["git_operations"] = tuple(obj["git_operations"])
        result = cls(**obj)
        result.validate()
        return result

    def validate(self) -> None:
        if type(self.schema_version) is not int or self.schema_version not in (1, 2):
            raise ValueError("invalid request version")
        if self.schema_version == 1:
            if any(v is not None for v in (self.network_policy_digest, self.authentication_scope, self.git_operations)):
                raise ValueError("invalid legacy request")
        elif (not isinstance(self.network_policy_digest, str)
              or not re.fullmatch(r"[0-9a-f]{64}", self.network_policy_digest)
              or not isinstance(self.authentication_scope, str)
              or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", self.authentication_scope)
              or self.git_operations != ("read",)):
            raise ValueError("invalid version 2 security binding")
        for name in ("request_id", "task_id"):
            if not isinstance(getattr(self, name), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", getattr(self, name)):
                raise ValueError("invalid identifier")
        for name in ("manifest_digest", "runtime_policy_digest", "runtime_contract_digest",
                     "executable_digest", "managed_config_digest"):
            if not isinstance(getattr(self, name), str) or not re.fullmatch(r"[0-9a-f]{64}", getattr(self, name)):
                raise ValueError("invalid digest")
        if not isinstance(self.workspace_revision, str) or not re.fullmatch(r"[0-9a-f]{40}", self.workspace_revision):
            raise ValueError("invalid revision")
        for value in (self.workspace_identity, self.executable_identity):
            if (not isinstance(value, str) or not value.startswith("/") or
                    str(PurePosixPath(value)) != value or ".." in PurePosixPath(value).parts or "\x00" in value):
                raise ValueError("invalid path")
        if (self.provider, self.model, self.variant) != (WORKER_PROVIDER, WORKER_MODEL, WORKER_VARIANT):
            raise ValueError("model binding mismatch")
        if (not isinstance(self.tool_permissions, tuple) or not self.tool_permissions
                or any(not isinstance(v, str) or not re.fullmatch(r"[a-z_*]{1,64}", v) for v in self.tool_permissions)
                or tuple(sorted(set(self.tool_permissions))) != self.tool_permissions):
            raise ValueError("invalid permissions")
        if (type(self.duration_seconds) is not int or not 0 < self.duration_seconds <= 300
                or type(self.request_budget) is not int or self.request_budget != 1
                or type(self.expires_at) is not int or self.expires_at <= 0
                or self.retry_policy != "none" or self.fallback_policy != "none"):
            raise ValueError("invalid bounds or policy")

    def canonical(self) -> str:
        self.validate()
        data = asdict(self)
        if self.schema_version == 1:
            for field in ("schema_version", "network_policy_digest", "authentication_scope", "git_operations"):
                del data[field]
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@dataclass(frozen=True)
class OperatorAuthorization:
    authorization_id: str
    operator_identity: str
    request_digest: str
    signature: str

    def payload(self) -> bytes:
        return json.dumps({"authorization_id": self.authorization_id, "operator_identity": self.operator_identity,
                           "request_digest": self.request_digest}, sort_keys=True,
                          separators=(",", ":")).encode()


@dataclass(frozen=True)
class ConsumptionRecord:
    authorization_id: str
    state: str


@dataclass(frozen=True)
class FixtureVerificationPolicy:
    """Synthetic HMAC fixture only; the caller supplying a key proves no identity."""
    operator_identity: str
    key: bytes


def request_digest(request: ApprovalRequest) -> str:
    return hashlib.sha256(request.canonical().encode()).hexdigest()


def verify_fixture(request: ApprovalRequest, authorization: OperatorAuthorization | None,
                   policy: FixtureVerificationPolicy, state: ConsumptionRecord,
                   *, now: int) -> tuple[bool, str]:
    try:
        request.validate()
        if not isinstance(policy, FixtureVerificationPolicy) or not isinstance(policy.key, bytes) or not policy.key:
            return False, "fixture_policy_invalid"
        if not isinstance(authorization, OperatorAuthorization):
            return False, "authorization_missing"
        if (not isinstance(authorization.authorization_id, str) or
                not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", authorization.authorization_id) or
                not isinstance(authorization.operator_identity, str) or
                not isinstance(authorization.signature, str) or
                not isinstance(authorization.request_digest, str)):
            return False, "authorization_invalid"
        if not policy.operator_identity or authorization.operator_identity != policy.operator_identity:
            return False, "issuer_untrusted"
        if not isinstance(state, ConsumptionRecord) or state.authorization_id != authorization.authorization_id or state.state != "issued":
            return False, "authorization_not_issued"
        if type(now) is not int or now < 0 or now >= request.expires_at:
            return False, "authorization_expired_or_time_invalid"
        if not hmac.compare_digest(authorization.request_digest, request_digest(request)):
            return False, "request_binding_mismatch"
        expected = hmac.new(policy.key, authorization.payload(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, authorization.signature):
            return False, "invalid_fixture_signature"
        return True, "fixture_valid_only"
    except (ValueError, TypeError, AttributeError):
        return False, "request_invalid"


def dry_run(request: ApprovalRequest, authorization: OperatorAuthorization | None,
            policy: FixtureVerificationPolicy, state: ConsumptionRecord, *, now: int) -> dict[str, Any]:
    structurally_valid = False
    binding_matches = False
    try:
        calculated = request_digest(request)
        structurally_valid = True
        binding_matches = (isinstance(authorization, OperatorAuthorization)
                           and isinstance(authorization.request_digest, str)
                           and hmac.compare_digest(calculated, authorization.request_digest))
    except (ValueError, TypeError, AttributeError):
        pass
    valid, reason = verify_fixture(request, authorization, policy, state, now=now)
    return {"request_structurally_valid": structurally_valid, "approval_binding_matches": binding_matches,
            "fixture_valid": valid, "reason": reason,
            "replay_would_be_rejected": isinstance(state, ConsumptionRecord) and state.state in ("consumed", "revoked"),
            "operator_authentication": "unverified", "ledger_state_authenticity": "unverified",
            "runtime_allowed": False, "actual_model_calls": 0}
