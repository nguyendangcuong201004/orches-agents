"""Offline Worker runtime binding and one-use authorization tests."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orches_controller.runtime import worker_preflight, worker_runtime


def _spec_mapping():
    managed = json.loads(worker_runtime.MANAGED_CONFIG.read_text(encoding="utf-8"))
    return {
        "task_manifest_sha256": "a" * 64,
        "workspace_revision": "b" * 40,
        "workspace_identity": "/tmp/disposable",
        "worker_executable_identity": str(worker_runtime.OPENCODE_EXECUTABLE) + ":" + "f" * 64,
        "managed_config_sha256": worker_runtime.digest(managed),
        "model": worker_runtime.WORKER_MODEL,
        "reasoning_variant": worker_runtime.WORKER_VARIANT,
        "network_policy_digest": "d" * 64,
        "authentication_scope": "synthetic",
        "execution_timeout_seconds": 300,
        "request_budget": 1,
        "git_operations": ["read", "commit"],
    }


class WorkerRuntimeSpecTests(unittest.TestCase):
    def test_valid_spec_binds_every_required_field(self):
        spec = worker_runtime.WorkerRuntimeSpec.from_mapping(_spec_mapping())
        spec.validate()
        self.assertEqual(spec.model, "opencode/deepseek-v4.1-flash-free#max")
        self.assertEqual(spec.reasoning_variant, "max")

    def test_unknown_fields_rejected(self):
        value = _spec_mapping()
        value["extra"] = True
        with self.assertRaises(ValueError):
            worker_runtime.WorkerRuntimeSpec.from_mapping(value)

    def test_paid_model_substitution_rejected(self):
        value = _spec_mapping()
        value["model"] = "opencode/gpt-5"
        value["reasoning_variant"] = "high"
        with self.assertRaises(ValueError):
            worker_runtime.WorkerRuntimeSpec.from_mapping(value).validate()

    def test_wrong_variant_rejected(self):
        value = _spec_mapping()
        value["reasoning_variant"] = "low"
        with self.assertRaises(ValueError):
            worker_runtime.WorkerRuntimeSpec.from_mapping(value).validate()

    def test_git_push_and_merge_rejected(self):
        for operation in ("push", "merge"):
            with self.subTest(operation=operation):
                value = _spec_mapping()
                value["git_operations"] = [operation]
                with self.assertRaises(ValueError):
                    worker_runtime.WorkerRuntimeSpec.from_mapping(value).validate()

    def test_non_integer_bounds_rejected(self):
        value = _spec_mapping()
        value["request_budget"] = "1"
        with self.assertRaises(ValueError):
            worker_runtime.WorkerRuntimeSpec.from_mapping(value)

    def test_command_builder_pins_model_and_agent_without_executing(self):
        spec = worker_runtime.WorkerRuntimeSpec.from_mapping(_spec_mapping())
        argv = worker_runtime.build_worker_command(
            spec, workspace="/tmp/disposable", message="synthetic task",
            expected_spec=spec, managed_config=json.loads(worker_runtime.MANAGED_CONFIG.read_text()))
        self.assertEqual(argv[0], str(worker_runtime.OPENCODE_EXECUTABLE))
        self.assertIn("run", argv)
        self.assertIn(spec.model, argv)
        self.assertNotIn("--auto", argv)

    def test_command_builder_rejects_unbound_workspace(self):
        spec = worker_runtime.WorkerRuntimeSpec.from_mapping(_spec_mapping())
        with self.assertRaises(ValueError):
            worker_runtime.build_worker_command(
                spec, workspace="/other/workspace", message="synthetic task",
                expected_spec=spec, managed_config=json.loads(worker_runtime.MANAGED_CONFIG.read_text()))


class AuthorizationTests(unittest.TestCase):
    KEY = b"test-operator-key"

    def _record(self, **overrides):
        base = {
            "authorization_id": "auth-1",
            "operator_identity": "operator-fixture",
            "task_manifest_sha256": "a" * 64,
            "workspace_revision": "b" * 40,
            "runtime_policy_digest": "e" * 64,
            "executable_config_digest": (_spec_mapping()["worker_executable_identity"] + ":" +
                                         _spec_mapping()["managed_config_sha256"]),
            "model": worker_runtime.WORKER_MODEL,
            "reasoning_variant": worker_runtime.WORKER_VARIANT,
            "max_execution_duration_seconds": 300,
            "request_budget": 1,
            "expires_at": 9999999999,
            "signature": "",
        }
        merged = {**base, **overrides}
        record = worker_runtime.AuthorizationRecord.from_mapping(merged)
        signature = worker_runtime.sign_authorization(record, self.KEY)
        return worker_runtime.AuthorizationRecord.from_mapping({**merged, "signature": signature})

    def test_valid_one_use_authorization(self):
        record = self._record()
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000)
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "authorized")

    def test_replay_is_rejected(self):
        record = self._record()
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000, consumed=True)
        self.assertFalse(ok)
        self.assertEqual(reason, "replayed_authorization")

    def test_expiration_is_rejected(self):
        record = self._record(expires_at=1000)
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000)
        self.assertFalse(ok)
        self.assertEqual(reason, "expired_authorization")

    def test_invalid_signature_is_rejected(self):
        record = self._record()
        forged = worker_runtime.AuthorizationRecord.from_mapping({
            **record.__dict__, "signature": "0" * 64})
        ok, reason = worker_runtime.validate_authorization(forged, key=self.KEY, now=1000)
        self.assertFalse(ok)
        self.assertEqual(reason, "invalid_signature")

    def test_manifest_digest_mismatch_is_rejected(self):
        record = self._record()
        spec = worker_runtime.WorkerRuntimeSpec.from_mapping({
            **_spec_mapping(),
            "task_manifest_sha256": "f" * 64,
        })
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000, spec=spec)
        self.assertFalse(ok)
        self.assertEqual(reason, "manifest_digest_mismatch")

    def test_usage_budget_mismatch_is_rejected(self):
        record = self._record(request_budget=2)
        spec = worker_runtime.WorkerRuntimeSpec.from_mapping(_spec_mapping())
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000, spec=spec)
        self.assertFalse(ok)
        self.assertEqual(reason, "usage_budget_mismatch")

    def test_wrong_model_is_rejected(self):
        record = self._record(model="paid/model")
        ok, reason = worker_runtime.validate_authorization(
            record, key=self.KEY, now=1000)
        self.assertFalse(ok)
        self.assertEqual(reason, "model_mismatch")


class ManagedConfigTests(unittest.TestCase):
    def test_exact_model_pin_and_empty_mcp_plugins(self):
        managed, blockers = worker_preflight._inspect_managed_config()
        self.assertEqual(blockers, [])
        self.assertEqual(managed["model"], worker_runtime.WORKER_MODEL)
        self.assertEqual(managed["mcp"], {})
        self.assertEqual(managed["plugin"], [])
        self.assertEqual(managed["permission"]["bash"], "deny")

    def test_paid_model_in_config_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            data = {"model": "opencode/paid-model", "mcp": {}, "plugin": [],
                    "permission": {"bash": "deny"}}
            path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(worker_preflight, "MANAGED_CONFIG", path):
                _, blockers = worker_preflight._inspect_managed_config()
        self.assertIn("managed_worker_model_mismatch", blockers)

    def test_unexpected_plugin_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            data = {"model": worker_runtime.WORKER_MODEL, "mcp": {},
                    "plugin": ["unexpected"], "permission": {"bash": "deny"}}
            path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(worker_preflight, "MANAGED_CONFIG", path):
                _, blockers = worker_preflight._inspect_managed_config()
        self.assertIn("managed_worker_unexpected_plugin", blockers)

    def test_worker_preflight_never_authorizes_live_inference(self):
        managed = {"model": worker_runtime.WORKER_MODEL, "mcp": {}, "plugin": [],
                   "permission": {"bash": "deny"}}
        with patch.object(worker_preflight, "_inspect_managed_config", return_value=(managed, [])), \
             patch.object(worker_preflight, "_executable_identity",
                          return_value=(True, "opencode:sha256", [])), \
             patch.object(worker_preflight, "_offline_cli_contract", return_value=[]):
            result = worker_preflight.worker_preflight()
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertEqual(result["provider_processes_started"], 0)
        self.assertEqual(result["agent_sessions_created"], 0)
        for name in worker_preflight.CHECKS:
            self.assertIn(result["checks"][name]["status"],
                          ("verified", "blocked", "unverified"))

    def test_bash_allowed_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            data = {"model": worker_runtime.WORKER_MODEL, "mcp": {}, "plugin": [],
                    "permission": {"bash": "allow"}}
            path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(worker_preflight, "MANAGED_CONFIG", path):
                _, blockers = worker_preflight._inspect_managed_config()
        self.assertIn("managed_worker_shell_or_network_not_denied", blockers)


if __name__ == "__main__":
    unittest.main()
