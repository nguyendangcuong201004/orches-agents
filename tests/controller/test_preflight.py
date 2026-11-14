"""Permanent, offline candidate inspection and fail-closed integration tests."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from orches_controller import preflight as integration
from orches_controller.controller import load_json, mock_approval

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_json((ROOT / "config/agent-policy.json").read_text())
EXAMPLE = load_json((ROOT / "config/example-task.json").read_text())


def request(role):
    manifest = copy.deepcopy(EXAMPLE)
    manifest.update(copy.deepcopy(POLICY["roles"][role]))
    manifest["role"] = role
    manifest["review_revision"] = "c" * 40 if role == "reviewer" else None
    return manifest


def approval(manifest):
    return mock_approval(manifest, POLICY, manifest["target_base_revision"])


def synthetic_inspection(role):
    return {
        "profile_matches": True,
        "command_matches": True,
        "declared_mcp": False,
        "managed_path_matches": True if role == "worker" else None,
        "native_permissions": integration.NATIVE_WORKER.copy() if role == "worker" else None,
        "generation_probe_matches": True if role == "worker" else None,
    }


class PreflightTests(unittest.TestCase):
    def test_synthetic_preview_for_each_role_stays_blocked(self):
        for role in POLICY["roles"]:
            with self.subTest(role=role):
                item = request(role)
                with patch.object(integration, "_candidate_identity", return_value=None), \
                     patch.object(integration, "_inspect", return_value=synthetic_inspection(role)):
                    result = integration.preflight(item, POLICY, approval(item))
                self.assertTrue(result["admission_valid"])
                self.assertTrue(result["candidate_contract_verified"])
                self.assertFalse(result["configuration_verified"])
                self.assertFalse(result["security_preflight_passed"])
                self.assertFalse(result["runtime_allowed"])
                self.assertIn("runtime_environment_unverified", result["blockers"])
                self.assertEqual(result["preview"]["model"], POLICY["roles"][role]["model"])
                if role == "reviewer":
                    self.assertIn("mcp_and_plugin_inventory_unverified", result["blockers"])
                    self.assertIn("reviewer_codex_home_unverified", result["blockers"])
                if role == "worker":
                    self.assertIn("worker_shell_is_not_contained", result["blockers"])
                    self.assertEqual(result["preview"]["opencode_native_permissions"]["skill"], "allow")

    def test_candidate_unavailable_or_revision_mismatch_fails_closed(self):
        item = request("planner")
        for error in ("candidate_location_invalid", "candidate_revision_mismatch",
                      "candidate_wheel_mismatch", "candidate_installation_mismatch"):
            with self.subTest(error=error), \
                 patch.object(integration, "_candidate_identity", return_value=error), \
                 patch.object(integration, "_inspect") as inspect:
                result = integration.preflight(item, POLICY, approval(item))
                self.assertIn(error, result["blockers"])
                self.assertFalse(result["candidate_contract_verified"])
                inspect.assert_not_called()
        with patch.object(integration, "CANDIDATE", ROOT / "nonexistent-candidate"):
            self.assertEqual(integration._candidate_identity(), "candidate_identity_unverifiable")

    def test_candidate_unexpected_mcp_or_plugin_command_rejected(self):
        item = request("reviewer")
        for change in ({"declared_mcp": True}, {"command_matches": False},
                       {"profile_matches": False}):
            probe = synthetic_inspection("reviewer")
            probe.update(change)
            with self.subTest(change=change), \
                 patch.object(integration, "_candidate_identity", return_value=None), \
                 patch.object(integration, "_inspect", return_value=probe):
                result = integration.preflight(item, POLICY, approval(item))
                self.assertFalse(result["candidate_contract_verified"])
                self.assertIn("candidate_profile_or_command_mismatch", result["blockers"])

    def test_invalid_or_forged_manifest_never_reaches_candidate(self):
        cases = [
            ("worker", "model", "opencode/deepseek-v4.1-flash-free"),
            ("worker", "model", "opencode/deepseek-v4.1-flash#max"),
            ("reviewer", "tool_grants", ["*"]),
            ("reviewer", "mcp_servers", ["bad"]),
            ("reviewer", "plugins", ["bad"]),
            ("reviewer", "launch_flags", ["--yolo"]),
            ("planner", "profile", "unknown"),
            ("planner", "role", "unknown"),
            ("planner", "approved", True),
        ]
        for role, key, value in cases:
            item = request(role)
            item[key] = value
            with self.subTest(key=key, value=value), \
                 patch.object(integration, "_candidate_identity") as identity:
                result = integration.preflight(item, POLICY, approval(item))
                self.assertFalse(result["admission_valid"])
                self.assertFalse(result["runtime_allowed"])
                identity.assert_not_called()

    def test_approval_and_revision_binding(self):
        item = request("reviewer")
        approved = approval(item)
        self.assertFalse(integration.preflight(item, POLICY)["admission_valid"])
        item["target_base_revision"] = "b" * 40
        result = integration.preflight(item, POLICY, approved)
        self.assertFalse(result["admission_valid"])
        self.assertIn("approved_revision_mismatch", result["admission"]["reasons"])
        item = request("reviewer")
        item["review_revision"] = "d" * 40
        self.assertIn("mock_approval_mismatch",
                      integration.preflight(item, POLICY, approved)["admission"]["reasons"])

    def test_output_is_deterministic_and_redacts_request_content(self):
        item = request("planner")
        item["task_id"] = "SYNTHETIC_SECRET"
        item["target_repository"] = "/SYNTHETIC_SECRET"
        with patch.object(integration, "_candidate_identity", return_value=None), \
             patch.object(integration, "_inspect", return_value=synthetic_inspection("planner")):
            first = integration.preflight(item, POLICY, approval(item))
            second = integration.preflight(copy.deepcopy(item), POLICY, approval(item))
        self.assertEqual(first, second)
        self.assertNotIn("SYNTHETIC_SECRET", json.dumps(first))
        self.assertTrue(first["preview"]["task_id"].startswith("sha256:"))

    def test_missing_worker_generation_or_permission_mapping_blocks_contract(self):
        item = request("worker")
        for change in ({"generation_probe_matches": False}, {"managed_path_matches": False},
                       {"native_permissions": {}}, {"command_matches": False}):
            probe = synthetic_inspection("worker")
            probe.update(change)
            with self.subTest(change=change), \
                 patch.object(integration, "_candidate_identity", return_value=None), \
                 patch.object(integration, "_inspect", return_value=probe):
                self.assertFalse(integration.preflight(item, POLICY, approval(item))[
                    "candidate_contract_verified"])

    def test_cli_invalid_request_and_preflight_never_enable_runtime(self):
        cmd = [sys.executable, "-m", "orches_controller", str(ROOT / "config/example-task.json"),
               "--preflight"]
        denied = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
        inspected = subprocess.run(cmd + ["--mock-approval"], cwd=ROOT, capture_output=True,
                                   text=True, check=False)
        self.assertEqual(denied.returncode, 1)
        self.assertFalse(json.loads(denied.stdout)["admission_valid"])
        self.assertEqual(inspected.returncode, 1)
        self.assertFalse(json.loads(inspected.stdout)["runtime_allowed"])
        refused_launch = subprocess.run(cmd + ["--launch"], cwd=ROOT, capture_output=True,
                                        text=True, check=False)
        self.assertEqual(refused_launch.returncode, 2)

    @unittest.skipUnless(integration.CANDIDATE.exists(), "isolated candidate not installed")
    def test_actual_pinned_candidate_contract_for_all_roles(self):
        self.assertIsNone(integration._candidate_identity())
        for role in ("supervisor", "planner", "worker", "reviewer"):
            with self.subTest(role=role):
                item = request(role)
                result = integration.preflight(item, POLICY, approval(item))
                self.assertTrue(result["candidate_contract_verified"], result["blockers"])
                self.assertFalse(result["runtime_allowed"])
                if role == "worker":
                    self.assertEqual(result["preview"]["model"],
                                     "opencode/deepseek-v4.1-flash-free#max")
                    self.assertEqual(result["preview"]["sanitized_command_core"], [
                        "opencode", "mini", "--standalone", "--agent", "worker",
                        "--model", "opencode/deepseek-v4.1-flash-free#max",
                    ])
                    self.assertEqual(result["preview"]["opencode_generation_fixture"],
                                     "synthetic_v2_and_refusals_passed")

    @unittest.skipUnless(integration.CANDIDATE.exists(), "isolated candidate not installed")
    def test_actual_candidate_revision_mismatch_rejected(self):
        with patch.object(integration, "REVISION", "0" * 40):
            self.assertEqual(integration._candidate_identity(), "candidate_revision_mismatch")

    @unittest.skipUnless(integration.CANDIDATE.exists(), "isolated candidate not installed")
    def test_actual_candidate_plugin_projection_fails_command_check(self):
        self.assertIsNone(integration._candidate_identity())
        inspection = integration._inspect(
            "reviewer", POLICY["roles"]["reviewer"], test_plugin_fixture=True
        )
        self.assertIsNotNone(inspection)
        self.assertFalse(inspection["command_matches"])


if __name__ == "__main__":
    unittest.main()
