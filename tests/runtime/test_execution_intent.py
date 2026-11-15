"""Provider-free end-to-end fixture contract reconciliation."""
import hashlib
import hmac
import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from orches_controller import controller
from orches_controller.pilot import harness
from orches_controller.reviewer_runtime import launcher, policy as review_policy, snapshot
from orches_controller.runtime import contract, offline_workflow, worker_runtime
from orches_controller.runtime.approval_contract import (
    ApprovalRequest, ConsumptionRecord, FixtureVerificationPolicy, OperatorAuthorization, request_digest,
)


class ExecutionIntentTests(unittest.TestCase):
    def setUp(self):
        self.policy = harness.policy()
        self.runtime = contract.load_contract()
        self.manifest = harness.make_manifest(Path("/synthetic/workspace"), harness.BASE_REVISION)
        self.spec = worker_runtime.WorkerRuntimeSpec(
            controller.digest(self.manifest), harness.BASE_REVISION, "/synthetic/workspace",
            str(worker_runtime.OPENCODE_EXECUTABLE) + ":" + "a" * 64, "b" * 64,
            worker_runtime.WORKER_MODEL, worker_runtime.WORKER_VARIANT, "c" * 64,
            "synthetic", 300, 1, ("read",))
        self.request = ApprovalRequest(
            "request-1", self.manifest["task_id"], controller.digest(self.manifest),
            self.spec.workspace_identity, self.spec.workspace_revision, controller.digest(self.policy),
            controller.digest(self.runtime), str(worker_runtime.OPENCODE_EXECUTABLE), "a" * 64, "b" * 64,
            worker_runtime.WORKER_PROVIDER, self.spec.model, self.spec.reasoning_variant,
            tuple(sorted(self.manifest["tool_grants"])), 300, 1, "none", "none", 2000,
            schema_version=2, network_policy_digest="c" * 64, authentication_scope="synthetic",
            git_operations=("read",))
        self.verification_policy = FixtureVerificationPolicy("fixture", b"fixture-only-key")
        unsigned = OperatorAuthorization("auth-1", "fixture", request_digest(self.request), "")
        self.authorization = replace(unsigned, signature=hmac.new(
            self.verification_policy.key, unsigned.payload(), hashlib.sha256).hexdigest())
        self.state = ConsumptionRecord("auth-1", "issued")
        self.worker = {"kind": "synthetic_worker", "diff_sha256": snapshot.DIFF_SHA256}
        evidence = {"task_id": "synthetic-pilot", "acceptance_ref": "synthetic-plan",
                    "base_revision": harness.BASE_REVISION, "diff_sha256": snapshot.DIFF_SHA256,
                    "files": snapshot.hashes(), "quality_gate": "synthetic-unit-tests-passed",
                    "reviewer_policy_sha256": review_policy.policy_digest()}
        self.review = {"task_id": self.manifest["task_id"], "manifest_digest": controller.digest(self.manifest),
                       "workspace_revision": harness.BASE_REVISION, "worker_output_sha256": snapshot.DIFF_SHA256,
                       "runtime_contract_version": 1, "review_policy_version": 1,
                       "verdict": launcher.verdict(evidence, passed=True)}

    def assess(self, **changes):
        args = {"manifest_text": json.dumps(self.manifest), "policy": self.policy,
                "runtime_contract": self.runtime, "request_text": self.request.canonical(),
                "spec": self.spec, "authorization": self.authorization,
                "verification_policy": self.verification_policy, "state": self.state,
                "now": 1000, "worker_result": self.worker, "review_report": self.review}
        args.update(changes)
        return offline_workflow.assess(**args)

    def test_complete_fixed_fixture_never_authorizes_live_execution(self):
        with patch("subprocess.Popen", side_effect=AssertionError("execution forbidden")):
            result = self.assess()
        self.assertEqual(result["fixture_decision"], "passed", result)
        self.assertEqual(result["reviewer_fixture"], "verified_fixture_only")
        self.assertFalse(result["runtime_allowed"])
        self.assertFalse(result["live_authorized"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertIn("NO_TRUSTED_ISSUER_AVAILABLE", result["runtime_prerequisites"])
        self.assertIn("NO_SAFE_RUNTIME_AVAILABLE", result["runtime_prerequisites"])

    def test_versioned_round_trip_and_legacy_rejected(self):
        self.assertEqual(ApprovalRequest.from_json(self.request.canonical()), self.request)
        legacy = replace(self.request, schema_version=1, network_policy_digest=None,
                         authentication_scope=None, git_operations=None)
        self.assertFalse(offline_workflow.reconcile(legacy, self.spec, self.manifest, self.policy, self.runtime))
        for text in (self.request.canonical()[:-1] + ',"schema_version":2}',
                     self.request.canonical().replace('"schema_version":2', '"schema_version":3'),
                     self.request.canonical().replace('"authentication_scope":"synthetic",', "")):
            self.assertEqual(self.assess(request_text=text)["fixture_decision"], "rejected")

    def test_worker_spec_mutations_do_not_reconcile(self):
        mutations = {"task_manifest_sha256": "0" * 64, "workspace_identity": "/other",
                     "workspace_revision": "0" * 40, "worker_executable_identity":
                     str(worker_runtime.OPENCODE_EXECUTABLE) + ":" + "0" * 64,
                     "managed_config_sha256": "0" * 64, "network_policy_digest": "0" * 64,
                     "authentication_scope": "other", "model": "paid", "reasoning_variant": "other",
                     "execution_timeout_seconds": 301, "request_budget": 2, "git_operations": ("read", "commit")}
        self.assertTrue(offline_workflow.reconcile(self.request, self.spec, self.manifest, self.policy, self.runtime))
        for field, value in mutations.items():
            with self.subTest(field=field):
                self.assertFalse(offline_workflow.reconcile(self.request, replace(self.spec, **{field: value}),
                                                             self.manifest, self.policy, self.runtime))

    def test_approval_mutations_rejected(self):
        for field, value in (("network_policy_digest", "0" * 64), ("authentication_scope", "other"),
                             ("git_operations", ("read", "commit")), ("retry_policy", "retry"),
                             ("fallback_policy", "paid"), ("tool_permissions", ("edit",))):
            with self.subTest(field=field):
                changed = replace(self.request, **{field: value})
                self.assertFalse(offline_workflow.reconcile(changed, self.spec, self.manifest,
                                                             self.policy, self.runtime))

    def test_reviewer_binding_and_evidence_mutations_fail(self):
        for field, value in (("task_id", "other"), ("workspace_revision", "0" * 40),
                             ("manifest_digest", "0" * 64), ("worker_output_sha256", "0" * 64),
                             ("runtime_contract_version", 2), ("review_policy_version", 2)):
            with self.subTest(field=field):
                self.assertEqual(self.assess(review_report={**self.review, field: value})["fixture_decision"], "rejected")
        self.assertEqual(self.assess(worker_result={"kind": "synthetic_worker", "diff_sha256": "0" * 64})["fixture_decision"], "rejected")

    def test_fixture_expiration_replay_and_manifest_mutation_fail(self):
        for change in ({"now": 2000}, {"state": ConsumptionRecord("auth-1", "consumed")},
                       {"manifest_text": json.dumps({**self.manifest, "task_id": "other"})}):
            self.assertEqual(self.assess(**change)["fixture_decision"], "rejected")


if __name__ == "__main__":
    unittest.main()
