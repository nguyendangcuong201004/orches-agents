"""Behavioral tests for the offline Worker proposal; no provider is started."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from orches_controller.runtime import worker_config, worker_contract, worker_preflight, worker_runtime


class OfflineConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(worker_runtime.MANAGED_CONFIG.read_text(encoding="utf-8"))

    def test_project_policy_is_not_cli_schema_evidence(self):
        text = json.dumps(self.config)
        data, errors = worker_config.validate_managed_config(text)
        self.assertEqual(errors, [])
        self.assertEqual(data, self.config)
        dimensions = worker_config.configuration_dimensions(text)
        self.assertEqual(dimensions["project_policy_validity"], "verified")
        for key in ("installed_cli_schema_validity", "effective_runtime_permissions",
                    "configuration_inheritance", "model_identifier_compatibility"):
            self.assertEqual(dimensions[key], "unverified")

    def test_duplicate_keys_are_rejected_at_any_depth(self):
        for text in ('{"model":"x","model":"y"}', '{"permission":{"bash":"deny","bash":"allow"}}'):
            with self.subTest(text=text):
                self.assertIn("managed_worker_invalid_json", worker_config.validate_managed_config(text)[1])

    def test_policy_mutations_fail_closed(self):
        mutations = [
            ("unknown", lambda d: d.update({"unknown": True})),
            ("wrong model", lambda d: d.update({"model": "other/model#max"})),
            ("wrong variant", lambda d: d.update({"model": "opencode/deepseek-v4.1-flash-free#low"})),
            ("fallback", lambda d: d.update({"fallback": "paid/model"})),
            ("mcp", lambda d: d.update({"mcp": {"server": {}}})),
            ("plugin", lambda d: d.update({"plugin": ["plugin"]})),
            ("permission", lambda d: d["permission"].update({"task": "allow"})),
            ("type", lambda d: d.update({"mcp": []})),
            ("agent", lambda d: d.update({"agent": ["build"]})),
            ("extra permission", lambda d: d["permission"].update({"other": "allow"})),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                value = copy.deepcopy(self.config)
                mutate(value)
                self.assertTrue(worker_config.validate_managed_config(json.dumps(value))[1])

    def test_contract_is_static_and_rejects_substitution(self):
        value = worker_contract.hermetic_contract()
        self.assertTrue(worker_contract.validate_hermetic_contract(value))
        value["network"] = "host"
        self.assertFalse(worker_contract.validate_hermetic_contract(value))

    def test_preflight_does_not_execute_or_discover_personal_config(self):
        original_read = Path.read_text
        def project_only(path, *args, **kwargs):
            self.assertEqual(path, worker_preflight.MANAGED_CONFIG)
            return original_read(path, *args, **kwargs)
        with patch.object(worker_preflight, "_executable_identity", return_value=(False, None, [])), \
             patch.object(Path, "read_text", project_only), \
             patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")), \
             patch("os.listdir", side_effect=AssertionError("unexpected discovery")):
            result = worker_preflight.worker_preflight()
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertEqual(result["checks"]["process_ownership"]["status"], "blocked")
        self.assertEqual(result["checks"]["installed_cli_schema_validity"]["status"], "unverified")
        self.assertTrue(all({"status", "evidence", "reason", "scope"} <= set(item)
                            for item in result["checks"].values()))


class CommandBindingTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(worker_runtime.MANAGED_CONFIG.read_text(encoding="utf-8"))
        self.spec = worker_runtime.WorkerRuntimeSpec(
            task_manifest_sha256="a" * 64, workspace_revision="b" * 40,
            workspace_identity="/synthetic/workspace",
            worker_executable_identity=str(worker_runtime.OPENCODE_EXECUTABLE) + ":" + "c" * 64,
            managed_config_sha256=worker_runtime.digest(self.config),
            model=worker_runtime.WORKER_MODEL, reasoning_variant=worker_runtime.WORKER_VARIANT,
            network_policy_digest="d" * 64, authentication_scope="synthetic",
            execution_timeout_seconds=300, request_budget=1, git_operations=("read", "commit"))

    def command(self, spec, **overrides):
        args = {"workspace": "/synthetic/workspace", "message": "synthetic",
                "expected_spec": self.spec, "managed_config": self.config}
        args.update(overrides)
        return worker_runtime.build_worker_command(spec, **args)

    def test_command_is_nonexecuting_and_arguments_exact(self):
        with patch("subprocess.Popen", side_effect=AssertionError("execution forbidden")):
            self.assertEqual(self.command(self.spec), [
                str(worker_runtime.OPENCODE_EXECUTABLE), "run", "--standalone",
                "--model", worker_runtime.WORKER_MODEL, "--agent", "build", "--", "synthetic"])

    def test_mismatched_bindings_and_extra_flags_rejected(self):
        from dataclasses import replace
        for name, value in (("task_manifest_sha256", "f" * 64),
                            ("task_manifest_sha256", "invalid"),
                            ("network_policy_digest", "e" * 64),
                            ("managed_config_sha256", "0" * 64),
                            ("worker_executable_identity", "/other:" + "c" * 64),
                            ("worker_executable_identity", str(worker_runtime.OPENCODE_EXECUTABLE) + ":" + "e" * 64),
                            ("workspace_revision", "f" * 40),
                            ("execution_timeout_seconds", 301),
                            ("request_budget", 2),
                            ("git_operations", ("read", "push")),
                            ("reasoning_variant", "low")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.command(replace(self.spec, **{name: value}))
        with self.assertRaises(ValueError):
            self.command(self.spec, workspace="/other")
        with self.assertRaises(ValueError):
            self.command(self.spec, managed_config={**self.config, "agent": "other"})
        with self.assertRaises(TypeError):
            self.command(self.spec, extra_args=["--unsafe"])


if __name__ == "__main__":
    unittest.main()
