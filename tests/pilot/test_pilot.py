"""Synthetic pilot regression tests. No provider processes or network."""
from __future__ import annotations

import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orches_controller.controller import evaluate, mock_approval
from orches_controller.pilot import harness


class PilotTests(unittest.TestCase):
    def setUp(self):
        (harness.PROJECT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="pilot-test-")
        self.root_patch = patch.object(harness, "ROOT", Path(self.temp.name) / "pilots")
        self.root_patch.start()
        self.rules = harness.policy()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)

    def fixture(self, name="one"):
        harness.prepare(name)
        return harness.read_manifest(name)

    def execute(self, name, manifest):
        return harness.run(name, manifest, self.rules,
                           harness.synthetic_authorization(manifest, self.rules))

    def test_success_and_deterministic_report(self):
        one = self.fixture("one")
        two = self.fixture("two")
        first = self.execute("one", one)
        second = self.execute("two", two)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "passed")
        self.assertEqual(first["base_revision"], harness.BASE_REVISION)
        self.assertEqual(len(first["diff_sha256"]), 64)
        self.assertEqual(first["reviewer"], "mock_approved_fixed_patch")
        self.assertFalse(first["runtime_allowed"])
        self.assertEqual(first["actual_model_calls"], 0)

    def test_missing_and_changed_authorization(self):
        manifest = self.fixture()
        self.assertEqual(harness.run("one", manifest, self.rules, None)["status"], "rejected")
        auth = harness.synthetic_authorization(manifest, self.rules)
        changed = copy.deepcopy(manifest)
        changed["task_id"] = "another-task"
        self.assertEqual(harness.run("one", changed, self.rules, auth)["reason"],
                         "synthetic_authorization_mismatch")
        altered_policy = copy.deepcopy(self.rules)
        altered_policy["roles"]["worker"]["plugins"] = ["fixture"]
        self.assertFalse(harness.authorization_matches(auth, manifest, altered_policy))

    def test_admission_rejects_routing_permissions_plugins_rate_limit(self):
        manifest = self.fixture()
        cases = [
            ("model", "paid/model"), ("model", "opencode/deepseek-v4.1-flash-free"),
            ("tool_grants", ["*"]), ("mcp_servers", ["fixture"]),
            ("plugins", ["fixture"]), ("previous_provider_error", "rate_limit"),
            ("unknown", "value"),
        ]
        for field, value in cases:
            item = copy.deepcopy(manifest)
            item[field] = value
            with self.subTest(field=field):
                result = self.execute("one", item)
                self.assertEqual(result["status"], "rejected")
                self.assertFalse(result["runtime_allowed"])
        self.assertTrue(harness._exact_files(harness._paths("one")[1], harness.BASE_FILES, git=True))

    def test_reviewer_permission_and_plugin_mismatch(self):
        manifest = self.fixture()
        manifest.update(copy.deepcopy(self.rules["roles"]["reviewer"]))
        manifest.update(role="reviewer", review_revision=harness.BASE_REVISION)
        for field, value in (("tool_grants", ["*"]), ("mcp_servers", ["fixture"]),
                             ("plugins", ["fixture"]), ("reasoning", "medium")):
            item = copy.deepcopy(manifest)
            item[field] = value
            result = evaluate(item, self.rules, mock_approval(item, self.rules, harness.BASE_REVISION))
            self.assertEqual(result["decision"], "rejected")

    def test_revision_and_scope_binding(self):
        manifest = self.fixture()
        manifest["target_base_revision"] = "a" * 40
        self.assertEqual(self.execute("one", manifest)["reason"], "revision_or_worktree_mismatch")
        manifest["allowed_file_scope"] = ["../outside"]
        self.assertEqual(self.execute("one", manifest)["reason"], "admission_rejected")

    def test_unexpected_file_and_symlink_rejected(self):
        manifest = self.fixture()
        repo = harness._paths("one")[1]
        (repo / "unexpected").write_text("fixture")
        self.assertEqual(self.execute("one", manifest)["reason"], "unexpected_files_or_contents")
        (repo / "unexpected").unlink()
        (repo / "normalizer.py").unlink()
        (repo / "normalizer.py").symlink_to(repo / "README.md")
        self.assertEqual(self.execute("one", manifest)["reason"], "unexpected_files_or_contents")
        with self.assertRaises(harness.PilotError):
            harness._paths("../outside")

    def test_hardlink_rejected(self):
        manifest = self.fixture()
        home, repo = harness._paths("one")
        external = home / "decoy"
        external.write_text(harness.BASE_FILES["normalizer.py"])
        (repo / "normalizer.py").unlink()
        os.link(external, repo / "normalizer.py")
        self.assertEqual(self.execute("one", manifest)["reason"], "unexpected_files_or_contents")
        self.assertEqual(external.read_text(), harness.BASE_FILES["normalizer.py"])

    def test_failed_quality_gate(self):
        manifest = self.fixture()
        real_run = subprocess.run

        def fail_tests(args, **kwargs):
            if "-m" in args and "unittest" in args:
                return subprocess.CompletedProcess(args, 1)
            return real_run(args, **kwargs)

        with patch.object(harness.subprocess, "run", side_effect=fail_tests):
            result = self.execute("one", manifest)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "quality_gate_failed")
        self.assertEqual(result["reviewer"], "not_run")

    def test_fixed_subprocess_allowlist(self):
        manifest = self.fixture()
        real_run = subprocess.run
        seen = []

        def only_local(args, **kwargs):
            seen.append(args[0])
            self.assertIn(args[0], ["/usr/bin/git", harness.sys.executable])
            self.assertNotIn("cao", " ".join(args))
            self.assertNotIn("opencode", " ".join(args))
            self.assertNotIn("codex", " ".join(args))
            return real_run(args, **kwargs)

        with patch.object(harness.subprocess, "run", side_effect=only_local):
            self.assertEqual(self.execute("one", manifest)["status"], "passed")
        self.assertIn(harness.sys.executable, seen)

    def test_reviewer_fixture_tampering_blocks_fixture(self):
        manifest = self.fixture()
        home, _ = harness._paths("one")
        (home / "reviewer-codex" / "plugin.toml").write_text("fixture")
        with patch.object(harness, "_candidate_identity", return_value=None), \
             patch.object(harness, "_inspect", return_value=None), \
             patch.object(harness, "namespace_fixture", return_value="unavailable"):
            result = harness.readiness("one", manifest, self.rules)
        self.assertEqual(result["synthetic_reviewer_config"], "blocked")
        self.assertEqual(result["checks"]["reviewer_isolation"], "blocked")
        self.assertEqual(result["checks"]["worker_isolation"], "blocked")
        self.assertFalse(result["runtime_allowed"])

    def test_cli_has_no_launch_action(self):
        env = {"PATH": "/usr/bin:/bin", "HOME": "/dev/null",
               "PYTHONPATH": str(harness.PROJECT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
        result = subprocess.run(
            [sys.executable, "-m", "orches_controller.pilot", "launch", "--name", "test"],
            cwd=harness.PROJECT, env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("runtime_allowed\":true", result.stdout.replace(" ", ""))

    def test_report_refuses_injected_content(self):
        manifest = self.fixture()
        result = self.execute("one", manifest)
        harness.save_report("one", result)
        self.assertEqual(harness.read_report("one"), result)
        report = harness._paths("one")[0] / "report.json"
        report.write_text('{"secret":"fixture"}', encoding="utf-8")
        with self.assertRaises(harness.PilotError):
            harness.read_report("one")


if __name__ == "__main__":
    unittest.main()
