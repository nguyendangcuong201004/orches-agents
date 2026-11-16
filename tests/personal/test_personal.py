"""Focused tests for the trusted-local personal workflow.

Every workflow test uses the deterministic mock stages. No provider is
launched, no model request is made, and no credential is read.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from orches_controller import personal


class RepositoryFixture(unittest.TestCase):
    def setUp(self):
        parent = Path("/tmp/opencode")
        if not parent.is_dir():
            parent = Path(tempfile.gettempdir())
        self.temp = tempfile.TemporaryDirectory(
            dir=str(parent), prefix="orches-personal-test-"
        )
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def make_repo(self) -> Path:
        repo = self.root / "target"
        repo.mkdir()
        personal._git(repo, ["init", "-b", "main"])
        (repo / "README.md").write_text("# Target\n\nfixture\n", encoding="utf-8")
        (repo / "note.txt").write_text("tracked\n", encoding="utf-8")
        personal._git(repo, ["add", "-A"])
        personal._git(repo, ["commit", "-m", "fixture baseline"])
        return repo

    def make_task(self, name: str = "task.md") -> Path:
        task = self.root / name
        task.write_text(
            "# Task\n\nCreate `orches_mock_change.md` and update `README.md`.\n"
            "Do not commit, push, or open a pull request.\n",
            encoding="utf-8",
        )
        return task

    def make_run(self, *, name: str = "run"):
        repo = self.make_repo()
        task = self.make_task()
        run = self.root / name
        state = personal.create_plan(
            repo_path=repo,
            task_path=task,
            run_dir=run,
            dry_run=True,
            timeout=30,
        )
        return repo, task, run, state


class DemoAndStageTests(RepositoryFixture):
    def test_demo_end_to_end_preserves_main_and_worktree(self):
        report = personal.run_demo(root=self.root / "demos")
        self.assertEqual(report["review_verdict"], "approved")
        self.assertTrue(all(report["checks"].values()), report["checks"])
        self.assertTrue(Path(report["run_dir"]).is_dir())
        self.assertTrue(Path(report["worktree"]).is_dir())
        run = Path(report["run_dir"])
        state = json.loads((run / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(state["mode"], "dry_run")
        self.assertEqual(state["stages"]["worker"]["status"], "complete")
        self.assertEqual(state["stages"]["review"]["status"], "complete")
        approval = json.loads((run / "plan.approval.json").read_text(encoding="utf-8"))
        self.assertEqual(approval["method"], "demo-fixture-not-human-approval")
        self.assertEqual(approval["plan_sha256"], state["plan"]["sha256"])
        self.assertIn("approved", (run / "review.md").read_text(encoding="utf-8"))
        status = personal.get_status(run_dir=run)
        self.assertIn("Worktree (preserved):", status)
        self.assertIn("No commit, push, merge, or pull request", status)

    def test_demo_cleanup_removes_disposable_tree(self):
        report = personal.run_demo(cleanup=True, root=self.root / "demos")
        self.assertTrue(report["cleaned"])
        self.assertFalse(Path(report["demo_root"]).exists())

    def test_plan_requires_clean_target_repository(self):
        repo = self.make_repo()
        (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        with self.assertRaisesRegex(personal.WorkflowError, "uncommitted"):
            personal.create_plan(
                repo_path=repo,
                task_path=self.make_task(),
                run_dir=self.root / "run",
                dry_run=True,
                timeout=30,
            )

    def test_plan_refuses_controller_repository(self):
        task = self.root / "task.md"
        task.write_text("no\n", encoding="utf-8")
        with self.assertRaisesRegex(personal.WorkflowError, "controller repository"):
            personal.create_plan(
                repo_path=personal.CONTROLLER_ROOT,
                task_path=task,
                run_dir=self.root / "run",
                dry_run=True,
                timeout=30,
            )

    def test_plan_refuses_run_directory_inside_target(self):
        repo = self.make_repo()
        with self.assertRaisesRegex(personal.WorkflowError, "outside the target"):
            personal.create_plan(
                repo_path=repo,
                task_path=self.make_task(),
                run_dir=repo / "run",
                dry_run=True,
                timeout=30,
            )

    def test_implementation_requires_recorded_approval(self):
        _, _, run, state = self.make_run()
        with self.assertRaisesRegex(personal.WorkflowError, "not approved"):
            personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        state = personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        self.assertEqual(state["stages"]["worker"]["status"], "complete")

    def test_plan_tamper_after_approval_is_rejected(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        with (run / "plan.md").open("a", encoding="utf-8") as stream:
            stream.write("\nUnauthorized plan addition.\n")
        with self.assertRaisesRegex(personal.WorkflowError, "plan changed"):
            personal.implement_plan(run_dir=run, dry_run=True, timeout=30)

    def test_approval_mode_mismatch_is_rejected(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        path = run / "plan.approval.json"
        approval = json.loads(path.read_text(encoding="utf-8"))
        approval["mode"] = "real"
        path.write_text(json.dumps(approval), encoding="utf-8")
        with self.assertRaisesRegex(personal.WorkflowError, "run mode"):
            personal.implement_plan(run_dir=run, dry_run=True, timeout=30)

    def test_approval_mismatch_is_rejected(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, "0" * 64, method="test-fixture"
        )
        with self.assertRaisesRegex(personal.WorkflowError, "does not match"):
            personal.implement_plan(run_dir=run, dry_run=True, timeout=30)

    def test_review_rejects_tampered_diff(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        with (run / "changes.patch").open("a", encoding="utf-8") as stream:
            stream.write("\n# tampered\n")
        with self.assertRaisesRegex(personal.WorkflowError, "captured diff changed"):
            personal.review_changes(run_dir=run, dry_run=True, timeout=30)

    def test_review_rejects_worktree_change_after_capture(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        state = personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        worktree = Path(state["worker"]["worktree"])
        (worktree / "late-change.txt").write_text("late\n", encoding="utf-8")
        with self.assertRaisesRegex(personal.WorkflowError, "changed after the diff"):
            personal.review_changes(run_dir=run, dry_run=True, timeout=30)

    def test_capture_diff_includes_binary_and_nested_untracked_files(self):
        repo, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        state = personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        worktree = Path(state["worker"]["worktree"])
        (worktree / "nested").mkdir()
        (worktree / "nested" / "new.txt").write_text("nested\n", encoding="utf-8")
        (worktree / "asset.bin").write_bytes(b"\x00\x01\x02\xff")
        diff, _, paths = personal._capture_diff(worktree, state["base_head"])
        text = diff.decode("utf-8", "replace")
        self.assertIn("nested/new.txt", paths)
        self.assertIn("asset.bin", paths)
        self.assertIn("nested/new.txt", text)
        self.assertIn("asset.bin", text)
        self.assertIn("GIT binary patch", text)

    def test_status_after_implement_points_to_review(self):
        _, _, run, state = self.make_run()
        personal._record_approval(
            run, state, state["plan"]["sha256"], method="test-fixture"
        )
        personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        text = personal.get_status(run_dir=run)
        self.assertIn("scripts/personal.sh review --run-dir", text)
        self.assertIn("--dry-run", text)
        self.assertNotIn("Traceback", text)

    def test_status_does_not_modify_run(self):
        _, _, run, _ = self.make_run()
        before = (run / "run.json").read_bytes()
        text = personal.get_status(run_dir=run)
        self.assertEqual((run / "run.json").read_bytes(), before)
        self.assertIn("Plan approval: not recorded", text)
        self.assertIn("scripts/personal.sh approve", text)


class VerdictTests(unittest.TestCase):
    def test_markdown_and_plain_verdicts(self):
        for verdict in ("approved", "changes_requested", "blocked"):
            for template in (
                "Final verdict: {}",
                "**Final verdict:** {}",
                "**Final verdict:** `{}`",
                "**Final verdict**: {}",
                "- **Final verdict:** `{}` — explanation.",
            ):
                with self.subTest(verdict=verdict, template=template):
                    self.assertEqual(personal._review_verdict(template.format(verdict)), verdict)
        self.assertEqual(
            personal._review_verdict(
                "**Final verdict:** `approved` — the inspected change meets the stated behavior and scope."
            ),
            "approved",
        )

    def test_unknown_or_conflicting_verdicts_are_rejected(self):
        for report in (
            "Final verdict: unknown",
            "Final verdict: approved_extra",
            "Final verdict: approved\nFinal verdict: unknown",
            "Final verdict: approved\n**Final verdict:** `blocked`",
            "No verdict here",
        ):
            with self.subTest(report=report):
                with self.assertRaises(personal.WorkflowError):
                    personal._review_verdict(report)
        self.assertEqual(
            personal._review_verdict("Final verdict: approved\nFinal verdict: approved"),
            "approved",
        )


class ReviewRecoveryTests(RepositoryFixture):
    def failed_review(self):
        _, _, run, state = self.make_run()
        personal._record_approval(run, state, state["plan"]["sha256"], method="test-fixture")
        personal.implement_plan(run_dir=run, dry_run=True, timeout=30)
        report = "**Final verdict:** `approved` — the inspected change meets the stated behavior and scope.\n"
        with patch.object(personal, "_mock_review", return_value=report):
            with patch.object(personal, "_review_verdict", side_effect=personal.WorkflowError(personal.VERDICT_ERROR)):
                with self.assertRaises(personal.WorkflowError):
                    personal.review_changes(run_dir=run, dry_run=True, timeout=30)
        return run

    def test_cli_recovers_without_provider_or_report_changes(self):
        run = self.failed_review()
        before = (run / "review.md").read_bytes()
        output = StringIO()
        with patch.object(personal, "_run_provider", side_effect=AssertionError("provider called")):
            with redirect_stdout(output):
                code = personal.main(["recover-review", "--run-dir", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("Verdict: approved", output.getvalue())
        self.assertEqual((run / "review.md").read_bytes(), before)
        state = personal._load_state(run)
        self.assertEqual(state["stages"]["review"]["status"], "complete")
        self.assertNotIn("error", state["stages"]["review"])
        self.assertEqual(state["review"]["diff_sha256"], state["diff"]["sha256"])
        self.assertTrue((run / "worktree").is_dir())

    def test_legacy_real_review_metadata_recovers_offline(self):
        run = self.failed_review()
        state = personal._load_state(run)
        state["mode"] = "real"
        state["stages"]["review"].pop("prompt_sha256")
        state["stages"]["review"]["command"] = ["codex", "exec"]
        personal._save_state(run, state)
        approval_path = run / "plan.approval.json"
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
        approval["mode"] = "real"
        approval_path.write_text(json.dumps(approval), encoding="utf-8")
        with patch.object(personal, "_run_provider", side_effect=AssertionError("provider called")):
            result = personal.recover_review(run_dir=run)
        self.assertEqual(result["review"]["provider"], "codex")
        self.assertEqual(result["review"]["verdict"], "approved")

    def test_rejects_changed_evidence_and_provider_failures(self):
        run = self.failed_review()
        state_path = run / "run.json"
        original_state = state_path.read_bytes()
        files = {
            "review.md": b"\nchanged\n",
            "plan.md": b"\nchanged\n",
            "plan.approval.json": b"\nchanged\n",
            "changes.patch": b"\nchanged\n",
            "task.md": b"\nchanged\n",
            "review.prompt.md": b"\nchanged\n",
            "worktree/README.md": b"\nchanged\n",
        }
        for name, addition in files.items():
            path = run / name
            before = path.read_bytes()
            with self.subTest(changed=name):
                if name == "review.prompt.md":
                    path.write_bytes(before.replace(b"## Approved plan", b"## Changed plan"))
                else:
                    path.write_bytes(before + addition)
                with self.assertRaises(personal.WorkflowError):
                    personal.recover_review(run_dir=run)
                self.assertEqual(state_path.read_bytes(), original_state)
                path.write_bytes(before)
        for key, value in (("exit_code", 1), ("timed_out", True), ("exit_code", None),
                           ("error", "unrelated error"), ("status", "complete"),
                           ("prompt_sha256", "0" * 64)):
            with self.subTest(key=key, value=value):
                state = json.loads(original_state)
                state["stages"]["review"][key] = value
                state_path.write_text(json.dumps(state), encoding="utf-8")
                before = state_path.read_bytes()
                with self.assertRaises(personal.WorkflowError):
                    personal.recover_review(run_dir=run)
                self.assertEqual(state_path.read_bytes(), before)
        state_path.write_bytes(original_state)


class SafetyTests(RepositoryFixture):
    def test_provider_environment_does_not_forward_secret_variables(self):
        injected = {
            "OPENAI_API_KEY": "not-a-real-key",
            "AWS_SECRET_ACCESS_KEY": "not-a-real-secret",
            "GITHUB_TOKEN": "not-a-real-token",
            "SSH_AUTH_SOCK": "/tmp/not-a-real-agent",
            "ORCHES_TEST_SECRET": "not-a-real-secret",
            "CODEX_HOME": str(self.root / "codex-home"),
        }
        with patch.dict(os.environ, injected, clear=False):
            environment = personal._provider_env()
        for key in (
            "OPENAI_API_KEY",
            "AWS_SECRET_ACCESS_KEY",
            "GITHUB_TOKEN",
            "SSH_AUTH_SOCK",
            "ORCHES_TEST_SECRET",
        ):
            self.assertNotIn(key, environment)
        self.assertIn("PATH", environment)
        self.assertIn("HOME", environment)
        self.assertEqual(environment["GIT_TERMINAL_PROMPT"], "0")

    def test_codex_command_pins_read_only_profile_model_and_effort(self):
        command = personal._codex_command(
            "orches_planner",
            "gpt-6.1-terra",
            "xhigh",
            Path("/tmp/target"),
            Path("/tmp/run/plan.md"),
        )
        self.assertEqual(command[0], "codex")
        self.assertEqual(command[1], "exec")
        self.assertIn("--profile", command)
        self.assertEqual(command[command.index("--profile") + 1], "orches_planner")
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertEqual(command[command.index("--model") + 1], "gpt-6.1-terra")
        self.assertIn('model_reasoning_effort="xhigh"', command)
        self.assertIn("--ephemeral", command)
        self.assertIn("--json", command)
        self.assertEqual(command[-1], "-")
        self.assertNotIn("--yolo", command)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", command)

    def test_opencode_command_has_no_auto_approval(self):
        command = personal._opencode_command("orches_worker_deadbeef", "run-1")
        self.assertEqual(command[:2], ["opencode", "run"])
        self.assertIn("--standalone", command)
        self.assertEqual(command[command.index("--agent") + 1], "orches_worker_deadbeef")
        self.assertEqual(
            command[command.index("--model") + 1],
            "opencode/deepseek-v4.1-flash-free#max",
        )
        self.assertIn("--archived", command)
        self.assertNotIn("--auto", command)
        self.assertNotIn("--yolo", command)

    def test_worker_permissions_deny_shell_by_default(self):
        denied = personal._worker_permissions(False)
        allowed = personal._worker_permissions(True)
        denied_shell = [rule for rule in denied if rule["action"] == "shell"]
        allowed_shell = [rule for rule in allowed if rule["action"] == "shell"]
        self.assertEqual(denied_shell[-1]["effect"], "deny")
        self.assertEqual(allowed_shell[-1]["effect"], "allow")
        for rules in (denied, allowed):
            by_action = {}
            for rule in rules:
                by_action.setdefault(rule["action"], []).append(rule)
            self.assertEqual(by_action["external_directory"][-1]["effect"], "deny")
            self.assertEqual(by_action["subagent"][-1]["effect"], "deny")
            self.assertEqual(by_action["skill"][-1]["effect"], "deny")
            self.assertEqual(by_action["webfetch"][-1]["effect"], "deny")
            self.assertEqual(by_action["websearch"][-1]["effect"], "deny")
            self.assertEqual(by_action["execute"][-1]["effect"], "deny")
            edits = by_action["edit"]
            self.assertEqual([r["effect"] for r in edits if r["resource"] == "*.env"][-1], "deny")
            self.assertEqual(
                [r["effect"] for r in edits if r["resource"] == ".git/**"][-1], "deny"
            )

    def test_worker_agent_config_uses_v2_settings(self):
        config = personal._worker_agent_config()
        self.assertEqual(config["update"], "disable")
        self.assertEqual(config["share"], "disabled")
        self.assertNotIn("agents", config)

    def test_worker_markdown_agent_pins_model_and_shell_policy(self):
        text = personal._worker_agent_markdown("System prompt body", False)
        self.assertTrue(text.startswith("---\n"))
        self.assertIn('model: "opencode/deepseek-v4.1-flash-free#max"', text)
        self.assertIn('  - action: "shell"', text)
        self.assertIn('    effect: "deny"', text)
        self.assertTrue(text.endswith("System prompt body\n"))
        allowed = personal._worker_agent_markdown("System prompt body", True)
        self.assertIn('    effect: "allow"', allowed.split('action: "shell"', 1)[1])
        # Model-generated task text must not be placed in JSON configuration,
        # where OpenCode expands {env:...} and {file:...} references.
        self.assertNotIn('"system"', text)
        self.assertNotIn('{env:', text.split("---", 2)[2])

    def test_timeout_kills_the_provider_process_group(self):
        logs = self.root / "logs"
        result = personal._run_provider(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            cwd=self.root,
            stdin_text=None,
            timeout=1,
            environment=personal._provider_env(),
            stdout_log=logs / "out.log",
            stderr_log=logs / "err.log",
        )
        self.assertTrue(result.timed_out)
        self.assertLess(result.duration_seconds, 5)
        self.assertTrue((logs / "out.log").is_file())
        self.assertTrue((logs / "err.log").is_file())

    def test_approval_requires_an_interactive_terminal(self):
        _, _, run, _ = self.make_run()
        with patch.object(personal.sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(personal.WorkflowError, "interactive terminal"):
                personal.approve_plan(run_dir=run)
        self.assertFalse((run / "plan.approval.json").exists())


class CliTests(RepositoryFixture):
    def test_plan_and_status_cli_are_dry_run_only(self):
        repo = self.make_repo()
        task = self.make_task()
        run = self.root / "run"
        output = StringIO()
        with redirect_stdout(output):
            code = personal.main(
                [
                    "plan",
                    "--repo",
                    str(repo),
                    "--task",
                    str(task),
                    "--run-dir",
                    str(run),
                    "--dry-run",
                    "--timeout",
                    "30",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("dry-run", output.getvalue())
        self.assertIn("approve --run-dir", output.getvalue())
        output = StringIO()
        with redirect_stdout(output):
            code = personal.main(["status", "--run-dir", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("Plan approval: not recorded", output.getvalue())
        self.assertIn("Stages:", output.getvalue())

    def test_cli_reports_controlled_errors_without_traceback(self):
        stderr = StringIO()
        with patch.object(sys, "stderr", stderr):
            code = personal.main(["status", "--run-dir", str(self.root / "missing")])
        self.assertEqual(code, 2)
        self.assertIn("personal: error:", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
