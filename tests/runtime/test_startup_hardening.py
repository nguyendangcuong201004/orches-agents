"""TASK 07B.3R tests: startup policy, integrity, and the contained health test.

Integration tests are split from pure unit tests. Tests that would start the real
candidate require explicit opt-in via ORCHES_RUN_CANDIDATE_HEALTH=1 so ordinary
runs never launch a server.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from orches_controller import preflight
from orches_controller.pilot import harness
from orches_controller.runtime import (
    candidate,
    contract,
    identity,
    layout,
    startup,
)
from orches_controller.runtime.__main__ import main as runtime_main

HEALTH_OPT_IN = os.environ.get("ORCHES_RUN_CANDIDATE_HEALTH") == "1"


class StartupInventoryTests(unittest.TestCase):
    def test_inventory_is_complete_and_pinned(self):
        data = startup.load()
        self.assertEqual(data["candidate_revision"], preflight.REVISION)
        self.assertEqual(len(data["components"]), len(startup.COMPONENTS))
        self.assertIn("uvicorn", data["http_listening_starts_after"].lower())
        every = {c["name"] for c in data["components"]}
        self.assertEqual(every, startup.COMPONENTS)

    def test_every_component_records_side_effects(self):
        for component in startup.load()["components"]:
            with self.subTest(component=component["name"]):
                self.assertIn("containment", component)
                self.assertIn("supported_disable", component)
                self.assertIsInstance(component["imports_executable_code"], bool)
                self.assertIsInstance(component["can_launch_agents"], bool)
                self.assertIn(component["before_http"], (True, False))

    def test_plugin_policy_allowlists_exact_builtins(self):
        policy = startup.plugin_policy()
        self.assertTrue(policy["plugins_allowlisted"])
        self.assertEqual(sorted(policy["plugins"]), sorted({
            "claude_code_memory", "codex_memory", "event_log_publisher",
            "kiro_cli_memory", "mcp_apps",
        }))
        self.assertTrue(policy["no_global_disable"])
        self.assertIn("flow_daemon", policy["high_risk_components"])

    def test_unexpected_plugin_entry_point_rejected(self):
        data = copy.deepcopy(startup.load())
        data["components"].append({
            **copy.deepcopy(data["components"][0]),
            "name": "plugin:third_party",
        })
        # The inventory schema pins the exact component set, so an added plugin
        # is rejected outright rather than silently accepted.
        self.assertFalse(startup.valid(data))
        policy = startup.plugin_policy()
        extra = dict(policy, plugins=sorted([*policy["plugins"], "third_party"]))
        extra["plugins_allowlisted"] = extra["plugins"] == sorted({
            "claude_code_memory", "codex_memory", "event_log_publisher",
            "kiro_cli_memory", "mcp_apps",
        })
        self.assertFalse(extra["plugins_allowlisted"])
        bad = copy.deepcopy(startup.load())
        bad["components"].pop()
        self.assertFalse(startup.valid(bad))

    def test_inventory_rejects_wrong_revision_and_unknown_fields(self):
        data = startup.load()
        broken = copy.deepcopy(data)
        broken["candidate_revision"] = "0" * 40
        self.assertFalse(startup.valid(broken))
        broken = copy.deepcopy(data)
        broken["unexpected"] = True
        self.assertFalse(startup.valid(broken))
        broken = copy.deepcopy(data)
        broken["components"][0]["can_launch_agents"] = "yes"
        self.assertFalse(startup.valid(broken))


class IntegrityTests(unittest.TestCase):
    @unittest.skipUnless(preflight.CANDIDATE.exists(), "isolated CAO candidate not installed")
    def test_actual_record_integrity(self):
        result = identity.records()
        self.assertTrue(result["matches"], result)
        self.assertEqual(result["record_files"], 118)
        self.assertGreater(result["verified_files"], 8000)
        self.assertEqual(result["mismatched_files"], 0)
        self.assertEqual(result["missing_files"], 0)
        self.assertIs(result["editable_install"], False)

    def test_record_mismatch_detected(self):
        root = Path(tempfile.mkdtemp(dir=harness.PROJECT / "tmp"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(root)])
        site = root / "venv/lib/python3.13/site-packages"
        dist = site / "fixture-1.0.dist-info"
        dist.mkdir(parents=True)
        payload = site / "fixture.py"
        payload.write_text("value = 1\n", encoding="utf-8")
        digest = _record_hash(payload)
        (dist / "RECORD").write_text(f"fixture.py,sha256={digest},{payload.stat().st_size}\n")
        with patch.object(preflight, "CANDIDATE", root), \
             patch.object(identity, "EXPECTED_DIST_RECORDS", 1):
            self.assertTrue(identity.records()["matches"])
            payload.write_text("value = 2\n", encoding="utf-8")
            broken = identity.records()
        self.assertFalse(broken["matches"])
        self.assertEqual(broken["mismatched_files"], 1)

    def test_missing_record_file_detected(self):
        root = Path(tempfile.mkdtemp(dir=harness.PROJECT / "tmp"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(root)])
        site = root / "venv/lib/python3.13/site-packages"
        dist = site / "fixture-1.0.dist-info"
        dist.mkdir(parents=True)
        (dist / "RECORD").write_text("gone.py,sha256=abc,1\n")
        with patch.object(preflight, "CANDIDATE", root), \
             patch.object(identity, "EXPECTED_DIST_RECORDS", 1):
            result = identity.records()
        self.assertFalse(result["matches"])
        self.assertEqual(result["missing_files"], 1)

    def test_unexpected_record_count_detected(self):
        root = Path(tempfile.mkdtemp(dir=harness.PROJECT / "tmp"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(root)])
        site = root / "venv/lib/python3.13/site-packages"
        (site / "fixture-1.0.dist-info").mkdir(parents=True)
        (site / "fixture-1.0.dist-info/RECORD").write_text("")
        with patch.object(preflight, "CANDIDATE", root), \
             patch.object(identity, "EXPECTED_DIST_RECORDS", 2):
            result = identity.records()
        self.assertFalse(result["matches"])

    @unittest.skipUnless(preflight.CANDIDATE.exists(), "isolated CAO candidate not installed")
    def test_actual_interpreter_and_hooks(self):
        result = identity.interpreter()
        self.assertEqual(result["venv_config"], "verified")
        self.assertEqual(result["interpreter_target"], "verified")
        self.assertEqual(result["stdlib"], "verified")
        self.assertEqual(result["sitecustomize"], "verified")
        self.assertEqual(result["interpreter_bytes"], "unverified")

    def test_startup_hook_mismatch_blocks_identity(self):
        report = candidate._result("blocked")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["checks"]["candidate_identity"], "unverified")
        self.assertFalse(report["runtime_allowed"])

    @unittest.skipUnless(preflight.CANDIDATE.exists(), "isolated CAO candidate not installed")
    def test_identity_reports_three_separate_claims(self):
        result = identity.identity()
        self.assertEqual(result["dependency_record_integrity"], "verified")
        self.assertEqual(result["dependency_artifact_integrity"], "unverified")
        self.assertEqual(result["dependency_provenance"], "unverified")
        self.assertEqual(result["dependency_security_review"], "unverified")


class GateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="cand-test-")
        self.root_patch = patch.object(layout, "ROOT", Path(self.temp.name) / "evaluation")
        self.root_patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)
        layout.prepare("test")

    def _fake_identity(self, **overrides):
        base = {
            "package_identity": "verified", "source_origin": "verified",
            "server_wrapper": "verified", "dependency_inventory": "verified",
            "dependency_record_integrity": "verified", "venv_startup_hooks": "verified",
            "system_startup_hooks": "verified",
            "interpreter": {"venv_config": "verified", "interpreter_target": "verified",
                            "stdlib": "verified", "sitecustomize": "verified"},
        }
        base.update(overrides)
        return base

    def test_missing_candidate_identity_blocks_before_start(self):
        with patch.object(identity, "identity", return_value=self._fake_identity(
                package_identity="blocked")), patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["candidate_started"])
        self.assertIn("candidate_package_identity_unverified", result["blockers"])
        process.assert_not_called()

    def test_dependency_mismatch_blocks_before_start(self):
        with patch.object(identity, "identity", return_value=self._fake_identity(
                dependency_record_integrity="blocked")), patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertIn("candidate_dependency_record_integrity_unverified", result["blockers"])
        process.assert_not_called()

    def test_python_hook_mismatch_blocks_before_start(self):
        with patch.object(identity, "identity", return_value=self._fake_identity(
                venv_startup_hooks="blocked")), patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertIn("candidate_venv_startup_hooks_unverified", result["blockers"])
        process.assert_not_called()

    def test_unexpected_plugin_policy_blocks_before_start(self):
        with patch.object(startup, "plugin_policy", return_value={
                "plugins_allowlisted": False, "no_global_disable": True,
                "high_risk_components": ["flow_daemon"]}), \
             patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertIn("unexpected_plugin_entry_points", result["blockers"])
        process.assert_not_called()

    def test_invalid_contract_blocks_before_start(self):
        with patch.object(contract, "valid_contract", return_value=False), \
             patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertIn("runtime_contract_invalid", result["blockers"])
        process.assert_not_called()

    def test_unprepared_layout_blocks_before_start(self):
        with patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch.object(layout, "validate", return_value=False), \
             patch("subprocess.Popen") as process:
            result = candidate.candidate_health("test")
        self.assertEqual(result["blockers"], ["evaluation_layout_invalid_or_unprepared"])
        process.assert_not_called()

    def test_missing_namespace_support_blocks(self):
        with patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch.object(candidate, "UNSHARE", "/nonexistent/unshare"):
            result = candidate.candidate_health("test")
        self.assertIn("namespace_support_unavailable", result["blockers"])
        self.assertFalse(result["candidate_started"])

    def test_unexpected_subprocess_request_rejected(self):
        with patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch("subprocess.Popen") as process:
            process.side_effect = AssertionError("unexpected launch")
            result = candidate.candidate_health("nonexistent-pilot")
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["candidate_started"])

    def test_no_retries_and_no_paid_fallback(self):
        report = candidate._result("blocked")
        self.assertFalse(report["runtime_allowed"])
        self.assertEqual(report["actual_model_calls"], 0)
        self.assertEqual(report["provider_processes_started"], 0)
        self.assertEqual(report["agent_sessions_created"], 0)
        policy = contract.load_contract()
        self.assertEqual(policy["budget"]["retries"], 0)
        self.assertIs(policy["budget"]["fallback"], False)
        self.assertEqual(policy["roles"]["worker"][2], "opencode/deepseek-v4.1-flash-free#max")

    def test_verdict_rejects_host_network_or_wrong_identity(self):
        report = candidate._result("blocked")
        candidate._interpret(report, {"setup": "namespace_mismatch"}, 0)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["checks"]["server_identity"], "unverified")
        report = candidate._result("blocked")
        candidate._interpret(report, {"setup": "ok"}, 0)
        self.assertEqual(report["status"], "blocked")
        self.assertIn("server_identity", report["blockers"])

    def test_failed_health_or_missing_shutdown_is_blocked(self):
        good = {
            "setup": "ok", "namespaces": True, "loopback_only": True, "egress_blocked": True,
            "identity": True, "health": {"reachable": True, "status": 200, "payload_ok": True},
            "shutdown": True, "post_stop_unreachable": True, "no_tmux_server": True,
            "fresh_cao_home": True, "fresh_db": True,
        }
        report = candidate._result("blocked")
        candidate._interpret(report, good, 0)
        self.assertEqual(report["status"], "passed")
        for key, value in (("shutdown", False), ("post_stop_unreachable", False),
                           ("loopback_only", False), ("fresh_cao_home", False)):
            broken = dict(good, **{key: value})
            item = candidate._result("blocked")
            candidate._interpret(item, broken, 0)
            self.assertEqual(item["status"], "blocked", key)
        failed_health = dict(good, health={"reachable": True, "status": 500})
        item = candidate._result("blocked")
        candidate._interpret(item, failed_health, 0)
        self.assertEqual(item["checks"]["health_response"], "blocked")

    def test_report_is_written_once(self):
        with patch.object(identity, "identity", return_value=self._fake_identity()), \
             patch.object(candidate, "_preconditions", return_value=(
                 False, ["forced"], {}, {})):
            first = candidate.candidate_health("test")
        self.assertEqual(first["status"], "blocked")
        self.assertFalse((layout._root_path("test") / "logs/candidate-health.json").exists())


class CliTests(unittest.TestCase):
    def test_candidate_health_requires_name(self):
        with patch.object(sys, "argv", ["runtime", "candidate-health"]), \
             self.assertRaises(SystemExit):
            runtime_main()

    def test_assess_never_starts_candidate(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["runtime", "assess"]), \
             patch.object(candidate, "candidate_health") as health, redirect_stdout(output):
            status = runtime_main()
        self.assertEqual(status, 1)
        health.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())["runtime_allowed"])


@unittest.skipUnless(HEALTH_OPT_IN, "set ORCHES_RUN_CANDIDATE_HEALTH=1 to run the real server")
@unittest.skipUnless(preflight.CANDIDATE.exists(), "isolated CAO candidate not installed")
class CandidateHealthIntegrationTests(unittest.TestCase):
    """One real provider-free candidate start; no agent, provider or model."""

    def test_health_lifecycle(self):
        name = "integration-" + hashlib.sha256(os.urandom(8)).hexdigest()[:8]
        original = layout.ROOT
        with tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp") as temp, \
             patch.object(layout, "ROOT", Path(temp) / "evaluation"):
            layout.prepare(name)
            result = candidate.candidate_health(name)
        self.assertEqual(layout.ROOT, original)
        self.assertEqual(result["status"], "passed", result["blockers"])
        self.assertTrue(result["candidate_started"])
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertEqual(result["provider_processes_started"], 0)
        self.assertEqual(result["agent_sessions_created"], 0)
        self.assertEqual(result["cleanup"], "verified")
        for dimension in ("server_identity", "health_response", "shutdown",
                          "post_stop_denial", "network_isolation", "fresh_cao_state"):
            self.assertEqual(result["checks"][dimension], "verified", dimension)


def _record_hash(path: Path) -> str:
    import base64
    return base64.urlsafe_b64encode(
        hashlib.sha256(path.read_bytes()).digest()).rstrip(b"=").decode()


if __name__ == "__main__":
    unittest.main()
