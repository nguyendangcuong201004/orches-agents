"""Runtime assessment and synthetic lifecycle; no candidate server is launched."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from orches_controller import preflight
from orches_controller.pilot import harness
from orches_controller.reviewer_runtime import launcher as reviewer
from orches_controller.reviewer_runtime import snapshot as reviewer_snapshot
from orches_controller.runtime import assessment, contract, identity, layout, lifecycle
from orches_controller.runtime.__main__ import main as runtime_main


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        (harness.PROJECT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="runtime-test-")
        self.root_patch = patch.object(layout, "ROOT", Path(self.temp.name) / "evaluation")
        self.root_patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)

    def test_contract_pins_roles_and_rejects_every_override(self):
        rules = harness.policy()
        value = contract.load_contract()
        self.assertTrue(contract.valid_contract(value, rules))
        self.assertEqual(value["roles"]["worker"][2], "opencode/deepseek-v4.1-flash-free#max")
        changes = [
            ("unknown", "unexpected"), ("model", "paid"), ("reasoning", "medium"),
            ("mcp", "allow"), ("plugins", "allow"), ("reviewer_layer", None),
            ("reviewer_sandbox", "workspace-write"), ("caller_overrides", True),
            ("max_total_calls", 4), ("retries", 1), ("fallback", True),
            ("schema_version", True), ("executable", "/bin/sh"),
        ]
        for key, replacement in changes:
            item = copy.deepcopy(value)
            if key == "model":
                item["roles"]["worker"][2] = replacement
            elif key == "reasoning":
                item["roles"]["reviewer"][3] = replacement
            elif key in ("mcp", "plugins", "caller_overrides"):
                item["security"][key] = replacement
            elif key in ("reviewer_layer", "reviewer_sandbox"):
                item["environment"][key] = replacement
            elif key in ("max_total_calls", "retries", "fallback"):
                item["budget"][key] = replacement
            elif key == "executable":
                item["candidate"]["executables"] = [replacement]
            else:
                item[key] = replacement
            with self.subTest(key=key):
                self.assertFalse(contract.valid_contract(item, rules))
        rules["roles"]["worker"]["model"] = "paid"
        self.assertFalse(contract.valid_contract(value, rules))

    def test_identity_mismatch_fails_before_metadata(self):
        with patch.object(preflight, "_candidate_identity", return_value="candidate_revision_mismatch"), \
             patch.object(identity, "inventory") as inventory:
            result = identity.identity()
        self.assertEqual(result["package_identity"], "blocked")
        self.assertEqual(result["reason"], "candidate_revision_mismatch")
        inventory.assert_not_called()

    def test_dependency_inventory_mismatch(self):
        root = Path(self.temp.name) / "candidate"
        (root / "reports").mkdir(parents=True)
        site = root / "venv/lib/python3.13/site-packages"
        site.mkdir(parents=True)
        data = b"fixture==1.0\n"
        (root / "reports/resolved-requirements.txt").write_bytes(data)
        dist = SimpleNamespace(metadata={"Name": "fixture"}, version="2.0", entry_points=[])
        with patch.object(preflight, "CANDIDATE", root), \
             patch.object(identity, "INVENTORY_SHA256", hashlib.sha256(data).hexdigest()), \
             patch.object(identity, "distributions", return_value=[dist]):
            self.assertFalse(identity.inventory()["inventory_matches"])

    def test_layout_is_owner_only_and_rejects_env_or_paths(self):
        self.assertEqual(layout.prepare("test")["status"], "prepared")
        directory = layout._root_path("test")
        env = layout.environment(directory)
        self.assertTrue(layout.validate(directory, env))
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                    "CAO_HOME_DIR", "CODEX_HOME", "TMPDIR", "TMUX_TMPDIR"):
            modified = dict(env)
            modified[key] = "/unapproved"
            with self.subTest(key=key):
                self.assertFalse(layout.validate(directory, modified))
        self.assertFalse(layout.validate(directory, dict(env, unexpected="fixture")))
        with self.assertRaises(ValueError):
            layout._root_path("../escape")
        (directory / "codex").rmdir()
        (directory / "codex").symlink_to(directory / "home", target_is_directory=True)
        self.assertFalse(layout.validate(directory, env))

    def test_smoke_is_blocked_without_any_candidate_or_provider_process(self):
        layout.prepare("test")
        fake = {"package_identity": "verified", "source_origin": "verified",
                "server_wrapper": "verified", "dependency_inventory": "verified"}
        with patch.object(identity, "identity", return_value=fake), \
             patch("subprocess.Popen") as process:
            result = assessment.infrastructure_smoke("test")
            self.assertFalse(result["candidate_started"])
            self.assertIn("candidate_event_plugins_and_flow_daemon_not_contained", result["blockers"])
            self.assertEqual(result["health"], "not_attempted")
            self.assertFalse(result["runtime_allowed"])
            process.assert_not_called()
        directory = layout._root_path("test")
        self.assertTrue((directory / "logs/preflight-report.json").is_file())
        self.assertIn("evaluation_layout_invalid_or_unprepared",
                      assessment.infrastructure_smoke("test")["blockers"])

    def test_missing_or_untrusted_layout_never_starts_server(self):
        with patch.object(identity, "identity", return_value={
            "package_identity": "blocked", "source_origin": "blocked",
            "server_wrapper": "blocked", "dependency_inventory": "blocked",
        }), patch("subprocess.Popen") as process:
            result = assessment.infrastructure_smoke("missing")
        self.assertIn("evaluation_layout_invalid_or_unprepared", result["blockers"])
        self.assertFalse(result["candidate_started"])
        process.assert_not_called()

    def test_assessment_rejects_untrusted_evidence_and_mock_authority(self):
        candidate = {"package_identity": "verified", "dependency_artifact_integrity": "unverified",
                     "system_startup_hooks": "blocked"}
        with patch.object(identity, "identity", return_value=candidate), \
             patch.object(layout, "prepare") as prepare, patch.object(lifecycle, "exercise") as exercise:
            result = assessment.assess()
        self.assertEqual(result["status"], "no_go")
        self.assertEqual(result["checks"]["human_authorization"]["status"], "blocked")
        self.assertEqual(result["checks"]["synthetic_worker"]["status"], "unverified")
        self.assertEqual(result["checks"]["live_reviewer"]["status"], "blocked")
        self.assertFalse(result["runtime_allowed"])
        for item in result["checks"].values():
            self.assertEqual(set(item), {"status", "scope", "evidence", "limitation"})
        prepare.assert_not_called()
        exercise.assert_not_called()

    def test_synthetic_report_mismatch_blocks_consistency(self):
        pilot_root = Path(self.temp.name) / "pilot"
        report_dir = pilot_root / "test/reviewer-fixture/reports"
        report_dir.mkdir(parents=True)
        (report_dir / "result.json").write_text(
            '{"status":"passed","runtime_allowed":false,"review":{"verdict":"approved"}}'
        )
        with patch.object(harness, "ROOT", pilot_root), \
             patch.object(reviewer_snapshot, "verify_pilot", return_value={"fixture": True}), \
             patch.object(reviewer, "validate_verdict", return_value=True):
            revision_ok, status = assessment._pilot_evidence("test")
        self.assertTrue(revision_ok)
        self.assertEqual(status, "blocked")

    def test_valid_synthetic_evidence_never_authorizes_runtime(self):
        pilot_root = Path(self.temp.name) / "pilots"
        with patch.object(harness, "ROOT", pilot_root):
            harness.prepare("test")
            manifest = harness.read_manifest("test")
            rules = harness.policy()
            worker_report = harness.run("test", manifest, rules,
                                        harness.synthetic_authorization(manifest, rules))
            harness.save_report("test", worker_report)
            evidence = reviewer_snapshot.verify_pilot("test")
            checks = dict.fromkeys(reviewer.DIMENSIONS, "unverified")
            for key in ("immutable_snapshot_validation", "read_only_filesystem", "dedicated_codex_home",
                        "synthetic_mcp_inventory", "synthetic_plugin_hook_inventory", "model_reasoning_pin",
                        "network_namespace", "host_local_denial", "process_lifecycle",
                        "file_descriptor_isolation"):
                checks[key] = "verified"
            report_dir = pilot_root / "test/reviewer-synthetic/reports"
            report_dir.mkdir(parents=True)
            fixture_report = {
                "status": "passed", "reason": "synthetic_review_complete", "runtime_allowed": False,
                "actual_model_calls": 0, "checks": checks, "host_listener_positive_control": "verified",
                "cleanup": "verified", "review": reviewer.verdict(evidence, passed=True),
                "evidence": evidence,
            }
            (report_dir / "result.json").write_text(json.dumps(fixture_report))
            candidate = {"package_identity": "verified", "dependency_artifact_integrity": "unverified",
                         "system_startup_hooks": "unverified"}
            with patch.object(identity, "identity", return_value=candidate):
                result = assessment.assess("test")
            self.assertEqual(result["checks"]["repository_revision"]["status"], "verified")
            self.assertEqual(result["checks"]["reviewer_evidence_consistency"]["status"], "verified")
            self.assertEqual(result["checks"]["live_reviewer"]["status"], "blocked")
            self.assertFalse(result["runtime_allowed"])
            fixture_report["evidence"]["diff_sha256"] = "0" * 64
            (report_dir / "result.json").write_text(json.dumps(fixture_report))
            self.assertEqual(assessment._pilot_evidence("test")[1], "blocked")

    def test_fixture_lifecycle_success_and_failures(self):
        isolated_project = Path(self.temp.name) / "fixture-project"
        isolated_project.mkdir()
        with patch.object(lifecycle, "PROJECT", isolated_project):
            for mode, status in (("normal", "passed"), ("startup_fail", "startup_failed"),
                                 ("health_fail", "health_failed"), ("timeout", "timeout"),
                                 ("cleanup_fail", "cleanup_failed")):
                with self.subTest(mode=mode):
                    result = lifecycle.exercise(mode=mode)
                    self.assertEqual(result["status"], status, result)
                    self.assertFalse(result["candidate_started"])
                    self.assertFalse(result["runtime_allowed"])
                    if mode == "normal":
                        for field in ("environment", "health", "shutdown", "cleanup",
                                      "process_identity", "endpoint_unavailable_after_stop"):
                            self.assertEqual(result[field], "verified")

    def test_fixture_uses_only_fixed_python_and_no_shell(self):
        isolated_project = Path(self.temp.name) / "fixture-project"
        isolated_project.mkdir()
        original = subprocess.Popen

        def allowed(args, *pos, **kwargs):
            self.assertEqual(args[0], "/usr/bin/python3.13")
            self.assertEqual(args[-1], str(lifecycle.CHILD))
            self.assertFalse(kwargs.get("shell", False))
            return original(args, *pos, **kwargs)

        with patch.object(lifecycle, "PROJECT", isolated_project), \
             patch("subprocess.Popen", side_effect=allowed):
            result = lifecycle.exercise()
        self.assertEqual(result["status"], "passed")

    def test_actual_fixture_environment_mismatch_fails(self):
        isolated_project = Path(self.temp.name) / "fixture-project"
        isolated_project.mkdir()
        original = subprocess.Popen

        def mismatched(args, *pos, **kwargs):
            modified = dict(kwargs["env"])
            modified["HOME"] = "/dev/null"
            kwargs["env"] = modified
            return original(args, *pos, **kwargs)

        with patch.object(lifecycle, "PROJECT", isolated_project), \
             patch("subprocess.Popen", side_effect=mismatched):
            result = lifecycle.exercise()
        self.assertEqual(result["status"], "startup_failed")
        self.assertEqual(result["environment"], "unverified")
        self.assertFalse(result["candidate_started"])

    def test_candidate_origin_mismatch_blocks_identity(self):
        fake = {
            "package_identity": "verified", "source_origin": "blocked", "server_wrapper": "verified",
            "dependency_inventory": "verified", "dependency_artifact_integrity": "unverified",
            "system_startup_hooks": "unverified",
        }
        with patch.object(identity, "identity", return_value=fake):
            result = assessment.assess()
        self.assertEqual(result["checks"]["candidate_identity"]["status"], "blocked")
        self.assertFalse(result["runtime_allowed"])

    def test_assess_cli_is_nonzero_and_never_runs_fixture(self):
        fake = {"package_identity": "verified", "dependency_artifact_integrity": "unverified",
                "system_startup_hooks": "blocked"}
        output = io.StringIO()
        with patch.object(sys, "argv", ["runtime", "assess"]), \
             patch.object(identity, "identity", return_value=fake), \
             patch.object(lifecycle, "exercise") as exercise, redirect_stdout(output):
            status = runtime_main()
        self.assertEqual(status, 1)
        self.assertFalse(json.loads(output.getvalue())["runtime_allowed"])
        exercise.assert_not_called()

    @unittest.skipUnless(preflight.CANDIDATE.exists(), "isolated CAO candidate not installed")
    def test_actual_candidate_inventory_and_plugins_offline(self):
        result = identity.identity()
        self.assertEqual(result["package_identity"], "verified", result)
        self.assertEqual(result["source_origin"], "verified")
        self.assertEqual(result["dependency_inventory"], "verified")
        self.assertEqual(result["inventory_count"], 118)
        self.assertEqual(result["builtin_plugin_count"], 5)
        self.assertEqual(result["startup_event_plugins"], "blocked")
        self.assertEqual(result["dependency_artifact_integrity"], "unverified")
        self.assertEqual(result["venv_startup_hooks"], "verified")


if __name__ == "__main__":
    unittest.main()
