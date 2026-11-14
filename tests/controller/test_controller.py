"""Offline policy tests; no CAO, provider, network or credentials."""

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from orches_controller.controller import evaluate, load_json, mock_approval

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_json((ROOT / "config/agent-policy.json").read_text())
EXAMPLE = load_json((ROOT / "config/example-task.json").read_text())


def request(role):
    result = copy.deepcopy(EXAMPLE)
    result.update(copy.deepcopy(POLICY["roles"][role]))
    result["role"] = role
    result["review_revision"] = "c" * 40 if role == "reviewer" else None
    return result


def approval(manifest, policy=POLICY):
    return mock_approval(manifest, policy, manifest["target_base_revision"])


class AdmissionTests(unittest.TestCase):
    def test_approved_roles_are_simulations_only(self):
        for role in ("planner", "worker", "reviewer", "supervisor"):
            with self.subTest(role=role):
                item = request(role)
                result = evaluate(item, POLICY, approval(item))
                self.assertEqual(result["decision"], "accepted_dry_run")
                self.assertFalse(result["runtime_allowed"])
                self.assertFalse(result["plan"]["effective_configuration_verified"])
                self.assertEqual(result["plan"]["model"], POLICY["roles"][role]["model"])
                self.assertEqual(result["plan"]["profile"], POLICY["roles"][role]["profile"])
                self.assertEqual(result["plan"]["adapter"],
                                 "independent_reviewer_design" if role == "reviewer"
                                 else "cao_adapter_design")

    def test_unauthorized_values_rejected_even_if_mock_approved(self):
        cases = [
            ("planner", "role", "other", "unknown_role"),
            ("worker", "model", "opencode/deepseek-v4.1-flash#max", "unexpected_model"),
            ("worker", "model", "opencode/deepseek-v4.1-flash-free", "unexpected_model"),
            ("planner", "model", "another-model", "unexpected_model"),
            ("planner", "reasoning", "medium", "unexpected_reasoning"),
            ("reviewer", "reasoning", "medium", "unexpected_reasoning"),
            ("worker", "profile", "developer", "unexpected_profile"),
            ("planner", "provider", "other", "unexpected_provider"),
            ("reviewer", "security_profile", "other", "unexpected_security_profile"),
            ("reviewer", "tool_grants", ["*"], "unexpected_tool_grants"),
            ("worker", "tool_grants", ["fs_*", "execute_bash", "@cao-mcp-server"], "unexpected_tool_grants"),
            ("reviewer", "delegation_grants", ["fs_read", "fs_list", "@cao-mcp-server"], "unexpected_delegation_grants"),
            ("reviewer", "mcp_servers", ["unapproved"], "unexpected_mcp_servers"),
            ("reviewer", "plugins", ["injected"], "unexpected_plugins"),
            ("worker", "previous_provider_error", "rate_limit", "rate_limit_stop"),
            ("planner", "execution_authorization", "approved", "invalid_authorization_state"),
        ]
        for role, key, value, reason in cases:
            with self.subTest(role=role, key=key, value=value):
                item = request(role)
                item[key] = value
                result = evaluate(item, POLICY, approval(item))
                self.assertEqual(result["decision"], "rejected")
                self.assertIn(reason, result["reasons"])
                self.assertFalse(result["runtime_allowed"])

    def test_unrecognized_overrides_and_flags_rejected(self):
        for key in ("approved", "launch_flags", "command", "model_override",
                    "codex_config", "environment", "fallback_model"):
            with self.subTest(key=key):
                item = request("reviewer")
                item[key] = "--yolo"
                self.assertIn("invalid_manifest_fields", evaluate(item, POLICY, approval(item))["reasons"])

    def test_no_approval_and_manifest_cannot_supply_it(self):
        item = request("worker")
        self.assertIn("mock_approval_missing", evaluate(item, POLICY)["reasons"])
        item["approved"] = True
        result = evaluate(item, POLICY)
        self.assertIn("invalid_manifest_fields", result["reasons"])
        self.assertIn("mock_approval_missing", result["reasons"])

    def test_approval_binds_entire_manifest_and_policy(self):
        item = request("worker")
        approved = approval(item)
        item["required_checks"] = ["other-check"]
        self.assertIn("mock_approval_mismatch", evaluate(item, POLICY, approved)["reasons"])
        item = request("worker")
        item["target_base_revision"] = "b" * 40
        result = evaluate(item, POLICY, approved)
        self.assertIn("approved_revision_mismatch", result["reasons"])
        self.assertIn("mock_approval_mismatch", result["reasons"])
        changed_policy = copy.deepcopy(POLICY)
        changed_policy["roles"]["worker"]["model"] = "other"
        self.assertIn("mock_approval_mismatch", evaluate(request("worker"), changed_policy, approved)["reasons"])

    def test_unknown_policy_grants_rejected(self):
        policy = copy.deepcopy(POLICY)
        policy["roles"]["reviewer"]["mcp_servers"] = ["bad"]
        item = request("reviewer")
        self.assertIn("invalid_policy", evaluate(item, policy, approval(item, policy))["reasons"])

    def test_changed_policy_model_is_not_accepted_even_with_mock_approval(self):
        policy = copy.deepcopy(POLICY)
        policy["roles"]["worker"]["model"] = "paid-model"
        item = request("worker")
        item["model"] = "paid-model"
        self.assertIn("invalid_policy", evaluate(item, policy, approval(item, policy))["reasons"])

    def test_reviewer_requires_immutable_review_revision(self):
        item = request("reviewer")
        item["review_revision"] = "main"
        self.assertIn("invalid_review_revision", evaluate(item, POLICY, approval(item))["reasons"])

    def test_rate_limit_never_triggers_fallback(self):
        item = request("worker")
        item["previous_provider_error"] = "rate_limit"
        item["model"] = "opencode/deepseek-v4.1-flash#max"
        result = evaluate(item, POLICY, approval(item))
        self.assertIn("rate_limit_stop", result["reasons"])
        self.assertIn("unexpected_model", result["reasons"])

    def test_invalid_inputs_fail_closed(self):
        cases = [
            ("allowed_file_scope", ["../secret"]),
            ("allowed_file_scope", ["src/*"]),
            ("allowed_file_scope", []),
            ("target_base_revision", "main"),
            ("target_repository", "/a/../b"),
            ("required_checks", ["rm -rf /"]),
            ("retry_limit", True),
            ("retry_limit", -1),
            ("tool_grants", ["fs_read", "fs_read"]),
            ("plugins", [42]),
        ]
        for key, value in cases:
            with self.subTest(key=key):
                item = request("planner")
                item[key] = value
                self.assertEqual(evaluate(item, POLICY, approval(item))["decision"], "rejected")

    def test_repeated_decisions_are_deterministic(self):
        item = request("planner")
        self.assertEqual(evaluate(item, POLICY, approval(item)),
                         evaluate(copy.deepcopy(item), copy.deepcopy(POLICY), approval(item)))

    def test_audit_does_not_echo_untrusted_content(self):
        item = request("reviewer")
        item["command"] = "SYNTHETIC_SECRET_DO_NOT_ECHO"
        item["task_id"] = "SYNTHETIC_SECRET_DO_NOT_ECHO"
        result = json.dumps(evaluate(item, POLICY, approval(item)))
        self.assertNotIn("SYNTHETIC_SECRET_DO_NOT_ECHO", result)
        self.assertNotIn("target_repository", result)

    def test_duplicate_json_keys_and_nan_rejected(self):
        for text in ('{"x":1,"x":2}', '{"x":NaN}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                load_json(text)

    def test_cli_requires_explicit_mock_and_never_launches(self):
        cmd = [sys.executable, "-m", "orches_controller", str(ROOT / "config/example-task.json")]
        denied = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
        accepted = subprocess.run(cmd + ["--mock-approval"], cwd=ROOT,
                                  capture_output=True, text=True, check=False)
        self.assertEqual(denied.returncode, 1)
        self.assertIn("mock_approval_missing", json.loads(denied.stdout)["reasons"])
        self.assertEqual(accepted.returncode, 0)
        self.assertEqual(json.loads(accepted.stdout)["decision"], "accepted_dry_run")
        self.assertFalse(json.loads(accepted.stdout)["runtime_allowed"])


if __name__ == "__main__":
    unittest.main()
