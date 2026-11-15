"""Typed, non-executing Worker runtime specification and authorization contract."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

WORKER_MODEL = "opencode/deepseek-v4.1-flash-free#max"
WORKER_VARIANT = "max"
WORKER_PROVIDER = "opencode_cli"
MANAGED_CONFIG = Path(__file__).resolve().parents[3] / "config" / "opencode-worker.json"
OPENCODE_EXECUTABLE = Path("/home/cuong/.opencode/bin/opencode")
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_REQUEST_BUDGET = 1
GIT_OPERATIONS = ("read", "commit")


def digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class WorkerRuntimeSpec:
    """Immutable binding between one task, its workspace, runtime and policy."""

    task_manifest_sha256: str
    workspace_revision: str
    workspace_identity: str
    worker_executable_identity: str
    managed_config_sha256: str
    model: str
    reasoning_variant: str
    network_policy_digest: str
    authentication_scope: str
    execution_timeout_seconds: int
    request_budget: int
    git_operations: tuple[str, ...]

    @classmethod
    def from_mapping(cls, value: Any) -> WorkerRuntimeSpec:
        if not isinstance(value, dict):
            raise ValueError("worker runtime spec must be an object")
        expected = {field.name for field in fields(cls)}
        if set(value) != expected:
            raise ValueError("worker runtime spec fields mismatch")
        for key in ("task_manifest_sha256", "workspace_revision", "workspace_identity",
                    "worker_executable_identity", "managed_config_sha256", "model",
                    "reasoning_variant", "network_policy_digest", "authentication_scope"):
            if not isinstance(value[key], str) or not value[key]:
                raise ValueError(f"worker runtime spec field {key} invalid")
        if type(value["execution_timeout_seconds"]) is not int:
            raise ValueError("worker runtime spec timeout invalid")
        if type(value["request_budget"]) is not int:
            raise ValueError("worker runtime spec budget invalid")
        if not isinstance(value["git_operations"], list) or not all(
                isinstance(item, str) for item in value["git_operations"]):
            raise ValueError("worker runtime spec git operations invalid")
        return cls(
            task_manifest_sha256=value["task_manifest_sha256"],
            workspace_revision=value["workspace_revision"],
            workspace_identity=value["workspace_identity"],
            worker_executable_identity=value["worker_executable_identity"],
            managed_config_sha256=value["managed_config_sha256"],
            model=value["model"],
            reasoning_variant=value["reasoning_variant"],
            network_policy_digest=value["network_policy_digest"],
            authentication_scope=value["authentication_scope"],
            execution_timeout_seconds=value["execution_timeout_seconds"],
            request_budget=value["request_budget"],
            git_operations=tuple(value["git_operations"]),
        )

    def validate(self) -> None:
        for value, length in ((self.task_manifest_sha256, 64), (self.workspace_revision, 40),
                              (self.managed_config_sha256, 64), (self.network_policy_digest, 64)):
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{" + str(length) + r"}", value) is None:
                raise ValueError("invalid binding digest")
        if (not isinstance(self.workspace_identity, str) or
                not self.workspace_identity.startswith("/") or
                str(Path(self.workspace_identity)) != self.workspace_identity or
                ".." in Path(self.workspace_identity).parts):
            raise ValueError("invalid workspace identity")
        if (not isinstance(self.worker_executable_identity, str) or
                re.fullmatch(re.escape(str(OPENCODE_EXECUTABLE)) + r":[0-9a-f]{64}",
                             self.worker_executable_identity) is None):
            raise ValueError("invalid executable identity")
        if not isinstance(self.authentication_scope, str) or not self.authentication_scope:
            raise ValueError("invalid authentication scope")
        if self.model != WORKER_MODEL:
            raise ValueError("worker model is not the pinned project model")
        if not self.model.endswith("#" + self.reasoning_variant):
            raise ValueError("worker reasoning variant does not match model")
        if self.reasoning_variant != WORKER_VARIANT:
            raise ValueError("unsupported worker reasoning variant")
        if (type(self.execution_timeout_seconds) is not int or
                self.execution_timeout_seconds != DEFAULT_TIMEOUT_SECONDS or
                type(self.request_budget) is not int or self.request_budget != DEFAULT_REQUEST_BUDGET):
            raise ValueError("worker runtime bounds mismatch")
        if self.git_operations != GIT_OPERATIONS:
            raise ValueError("worker git operations mismatch")

    def to_mapping(self) -> dict[str, Any]:
        return {
            "task_manifest_sha256": self.task_manifest_sha256,
            "workspace_revision": self.workspace_revision,
            "workspace_identity": self.workspace_identity,
            "worker_executable_identity": self.worker_executable_identity,
            "managed_config_sha256": self.managed_config_sha256,
            "model": self.model,
            "reasoning_variant": self.reasoning_variant,
            "network_policy_digest": self.network_policy_digest,
            "authentication_scope": self.authentication_scope,
            "execution_timeout_seconds": self.execution_timeout_seconds,
            "request_budget": self.request_budget,
            "git_operations": list(self.git_operations),
        }


@dataclass(frozen=True)
class AuthorizationRecord:
    """One-use operator approval bound to one Worker execution."""

    authorization_id: str
    operator_identity: str
    task_manifest_sha256: str
    workspace_revision: str
    runtime_policy_digest: str
    executable_config_digest: str
    model: str
    reasoning_variant: str
    max_execution_duration_seconds: int
    request_budget: int
    expires_at: int
    signature: str

    @classmethod
    def from_mapping(cls, value: Any) -> AuthorizationRecord:
        if not isinstance(value, dict):
            raise ValueError("authorization must be an object")
        expected = {field.name for field in fields(cls)}
        if set(value) != expected:
            raise ValueError("authorization fields mismatch")
        return cls(**{key: value[key] for key in expected})

    def binding_payload(self) -> str:
        payload = {
            "authorization_id": self.authorization_id,
            "operator_identity": self.operator_identity,
            "task_manifest_sha256": self.task_manifest_sha256,
            "workspace_revision": self.workspace_revision,
            "runtime_policy_digest": self.runtime_policy_digest,
            "executable_config_digest": self.executable_config_digest,
            "model": self.model,
            "reasoning_variant": self.reasoning_variant,
            "max_execution_duration_seconds": self.max_execution_duration_seconds,
            "request_budget": self.request_budget,
            "expires_at": self.expires_at,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def sign_authorization(record: AuthorizationRecord, key: bytes) -> str:
    return hmac.new(key, record.binding_payload().encode("utf-8"), hashlib.sha256).hexdigest()


def validate_authorization(
    record: AuthorizationRecord,
    *,
    key: bytes,
    now: int,
    spec: WorkerRuntimeSpec | None = None,
    consumed: bool = False,
) -> tuple[bool, str]:
    """Validate signature, expiry, one-use state and optional runtime binding."""
    if consumed:
        return False, "replayed_authorization"
    if now >= record.expires_at:
        return False, "expired_authorization"
    expected = sign_authorization(record, key)
    if not hmac.compare_digest(expected, record.signature):
        return False, "invalid_signature"
    if record.model != WORKER_MODEL or record.reasoning_variant != WORKER_VARIANT:
        return False, "model_mismatch"
    if record.request_budget < 1 or record.max_execution_duration_seconds <= 0:
        return False, "budget_invalid"
    if spec is not None:
        if record.task_manifest_sha256 != spec.task_manifest_sha256:
            return False, "manifest_digest_mismatch"
        if record.workspace_revision != spec.workspace_revision:
            return False, "workspace_revision_mismatch"
        if record.executable_config_digest != (
                spec.worker_executable_identity + ":" + spec.managed_config_sha256):
            return False, "executable_config_mismatch"
        if record.request_budget != spec.request_budget:
            return False, "usage_budget_mismatch"
        if record.max_execution_duration_seconds != spec.execution_timeout_seconds:
            return False, "timeout_budget_mismatch"
    return True, "authorized"


def build_worker_command(spec: WorkerRuntimeSpec, *, workspace: str, message: str,
                         expected_spec: WorkerRuntimeSpec,
                         managed_config: dict[str, Any]) -> list[str]:
    """Build an unverified argv sketch; caller must independently trust expected_spec.

    This does not launch, configure a working directory, or enforce permissions,
    budgets, isolation, identity, or authorization at runtime.
    """
    from .worker_config import validate_managed_config

    spec.validate()
    expected_spec.validate()
    if spec != expected_spec:
        raise ValueError("worker runtime binding mismatch")
    _, errors = validate_managed_config(json.dumps(managed_config))
    if errors or digest(managed_config) != spec.managed_config_sha256:
        raise ValueError("managed configuration binding mismatch")
    if workspace != spec.workspace_identity:
        raise ValueError("worker workspace does not match the bound identity")
    if not isinstance(message, str) or not message:
        raise ValueError("worker message invalid")
    return [
        str(OPENCODE_EXECUTABLE),
        "run",
        "--standalone",
        "--model",
        spec.model,
        "--agent",
        "build",
        "--",
        message,
    ]


__all__ = [
    "build_worker_command",
    "WORKER_MODEL",
    "WORKER_VARIANT",
    "WORKER_PROVIDER",
    "MANAGED_CONFIG",
    "OPENCODE_EXECUTABLE",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_REQUEST_BUDGET",
    "GIT_OPERATIONS",
    "digest",
    "WorkerRuntimeSpec",
    "AuthorizationRecord",
    "sign_authorization",
    "validate_authorization",
]
