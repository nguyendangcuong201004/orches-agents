"""Fixed, non-executing contract reconciliation; not an orchestration engine."""
from __future__ import annotations

from typing import Any

from .. import controller
from ..pilot import harness
from ..reviewer_runtime import launcher as reviewer
from ..reviewer_runtime import policy as review_policy
from ..reviewer_runtime import snapshot
from . import contract
from .approval_contract import (ApprovalRequest, ConsumptionRecord, FixtureVerificationPolicy,
                                OperatorAuthorization, verify_fixture)
from .worker_runtime import WorkerRuntimeSpec, WORKER_PROVIDER


def reconcile(request: ApprovalRequest, spec: WorkerRuntimeSpec, manifest: dict[str, Any],
              policy: dict[str, Any], runtime_contract: dict[str, Any]) -> bool:
    """Compare all fields available in the independently supplied fixture inputs."""
    try:
        request.validate()
        spec.validate()
        if request.schema_version != 2 or not contract.valid_contract(runtime_contract, policy):
            return False
        if manifest.get("role") != "worker" or controller.evaluate(
                manifest, policy, controller.mock_approval(manifest, policy, manifest["target_base_revision"])
        )["decision"] != "accepted_dry_run":
            return False
        return (
            request.task_id == manifest["task_id"]
            and request.manifest_digest == controller.digest(manifest) == spec.task_manifest_sha256
            and request.runtime_policy_digest == controller.digest(policy)
            and request.runtime_contract_digest == controller.digest(runtime_contract)
            and request.workspace_identity == manifest["target_repository"] == spec.workspace_identity
            and request.workspace_revision == manifest["target_base_revision"] == spec.workspace_revision
            and request.executable_identity + ":" + request.executable_digest == spec.worker_executable_identity
            and request.managed_config_digest == spec.managed_config_sha256
            and request.network_policy_digest == spec.network_policy_digest
            and request.authentication_scope == spec.authentication_scope
            and request.git_operations == spec.git_operations == ("read",)
            and request.provider == manifest["provider"] == WORKER_PROVIDER
            and request.model == manifest["model"] == spec.model
            and request.variant == manifest["reasoning"] == spec.reasoning_variant
            and request.tool_permissions == tuple(sorted(manifest["tool_grants"]))
            and request.duration_seconds == spec.execution_timeout_seconds
            and request.request_budget == spec.request_budget
            and request.retry_policy == "none" and manifest["retry_limit"] == 0
            and request.fallback_policy == "none"
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def assess(manifest_text: str, policy: dict[str, Any], runtime_contract: dict[str, Any],
           request_text: str, spec: WorkerRuntimeSpec,
           authorization: OperatorAuthorization, verification_policy: FixtureVerificationPolicy,
           state: ConsumptionRecord, *, now: int, worker_result: Any, review_report: Any) -> dict[str, Any]:
    """Evaluate synthetic inputs without filesystem mutation or any process execution."""
    result: dict[str, Any] = {
        "planner_fixture": "blocked",
        "contract_validity": "blocked", "manifest_binding": "blocked", "workspace_binding": "blocked",
        "worker_spec_consistency": "blocked", "approval_fixture": "blocked", "reviewer_fixture": "blocked",
        "runtime_prerequisites": ["NO_TRUSTED_ISSUER_AVAILABLE", "NO_SAFE_RUNTIME_AVAILABLE",
                                  "launcher_ownership_unverified", "trusted_time_unverified",
                                  "anti_rollback_unverified", "hermetic_opencode_unverified",
                                  "cli_schema_unverified", "effective_permissions_unverified",
                                  "mcp_plugin_hook_isolation_unverified",
                                  "provider_transport_unavailable", "scoped_authentication_unverified",
                                  "request_accounting_unverified", "cost_enforcement_unverified"],
        "fixture_decision": "rejected", "live_authorized": False, "runtime_allowed": False,
        "actual_model_calls": 0,
    }
    try:
        manifest = controller.load_json(manifest_text)
        if not isinstance(manifest, dict) or manifest.get("role") != "worker":
            return result
        approval = controller.mock_approval(manifest, policy, manifest["target_base_revision"])
        if controller.evaluate(manifest, policy, approval)["decision"] != "accepted_dry_run":
            return result
        result["planner_fixture"] = "validated_manifest_fixture_only"
        request = ApprovalRequest.from_json(request_text)
        if request.schema_version != 2:
            return result
        result["contract_validity"] = "verified_fixture"
        if request.task_id != manifest["task_id"] or request.manifest_digest != controller.digest(manifest):
            return result
        result["manifest_binding"] = "verified_fixture"
        if request.workspace_identity != manifest["target_repository"] or request.workspace_revision != manifest["target_base_revision"]:
            return result
        result["workspace_binding"] = "verified_fixture"
        if not reconcile(request, spec, manifest, policy, runtime_contract):
            return result
        result["worker_spec_consistency"] = "verified_fixture"
        if not verify_fixture(request, authorization, verification_policy, state, now=now)[0]:
            return result
        result["approval_fixture"] = "verified_fixture_only"
        expected_worker = {"kind": "synthetic_worker", "diff_sha256": snapshot.DIFF_SHA256}
        if worker_result != expected_worker:
            return result
        evidence = {
            "task_id": "synthetic-pilot", "acceptance_ref": "synthetic-plan",
            "base_revision": harness.BASE_REVISION, "diff_sha256": snapshot.DIFF_SHA256,
            "files": snapshot.hashes(), "quality_gate": "synthetic-unit-tests-passed",
            "reviewer_policy_sha256": review_policy.policy_digest(),
        }
        expected_bindings = {
            "task_id": manifest["task_id"], "manifest_digest": controller.digest(manifest),
            "workspace_revision": request.workspace_revision, "worker_output_sha256": worker_result["diff_sha256"],
            "runtime_contract_version": runtime_contract["schema_version"],
            "review_policy_version": review_policy.load_policy()["schema_version"],
        }
        if (manifest["task_id"] != evidence["task_id"] or
                manifest["approved_plan_ref"] != evidence["acceptance_ref"] or
                request.workspace_revision != evidence["base_revision"] or
                not isinstance(review_report, dict) or set(review_report) != set(expected_bindings) | {"verdict"} or
                any(type(review_report[k]) is not type(v) or review_report[k] != v for k, v in expected_bindings.items()) or
                not reviewer.validate_verdict(review_report["verdict"], evidence, passed=True) or
                review_report["verdict"].get("verdict") != "approved"):
            return result
        result["reviewer_fixture"] = "verified_fixture_only"
        result["fixture_decision"] = "passed"
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        pass
    return result
