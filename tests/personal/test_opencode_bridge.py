"""Mock-only OpenCode bridge tests; no provider process is launched."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from unittest.mock import patch

from orches_controller import opencode_bridge as bridge, personal


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "target"
        self.repo.mkdir()
        personal._git(self.repo, ["init", "-b", "main"])
        (self.repo / "README.md").write_text("fixture\n")
        personal._git(self.repo, ["add", "-A"])
        personal._git(self.repo, ["commit", "-m", "fixture"])
        self.env = patch.dict(os.environ, {"ORCHES_PERSONAL_RUN_ROOT": str(self.root / "runs")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def call(self, args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = bridge.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_mock_flow_gates_resume_and_duplicate_stages(self):
        request = bridge.initialize(self.repo)
        task = "literal $(touch HACKED); `touch HACKED` 'quoted'\n"
        (request / "task.md").write_text(task)
        run = request / "run"
        with patch.object(personal, "_run_provider", side_effect=AssertionError("provider called")):
            code, output, _ = self.call(["plan", "--request", str(request), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertIn("Implementation Plan", output)
            self.assertEqual((run / "task.md").read_text(), task)
            self.assertFalse((self.repo / "HACKED").exists())
            self.assertEqual(self.call(["plan", "--request", str(request), "--dry-run"])[0], 2)
            self.assertEqual(self.call(["implement", "--run-dir", str(run)])[0], 2)
            with patch.object(sys.stdin, "isatty", return_value=False):
                self.assertEqual(self.call(["approve", "--run-dir", str(run)])[0], 2)
            self.assertFalse((run / "plan.approval.json").exists())
            with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="approve-plan"):
                self.assertEqual(self.call(["approve", "--run-dir", str(run)])[0], 0)
            self.assertEqual(self.call(["approve", "--run-dir", str(run)])[0], 2)
            self.assertEqual(self.call(["implement", "--run-dir", str(run)])[0], 0)
            self.assertEqual(self.call(["implement", "--run-dir", str(run)])[0], 2)
            self.assertEqual(self.call(["review", "--run-dir", str(run)])[0], 0)
            before = (run / "run.json").read_bytes()
            code, output, _ = self.call(["inspect", "--run-dir", str(run)])
            self.assertEqual(code, 0)
            self.assertIn("orches_mock_change.md", output)
            self.assertIn("Final verdict:** approved", output)
            self.assertEqual((run / "run.json").read_bytes(), before)
            self.assertEqual(self.call(["review", "--run-dir", str(run)])[0], 2)
            self.assertEqual((run / "run.json").read_bytes(), before)

    def test_lock_rejects_parallel_bridge_stages(self):
        request = bridge.initialize(self.repo)
        with bridge.stage_lock(request):
            code, _, error = self.call(["plan", "--request", str(request), "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("already running", error)

    def test_real_planning_cannot_run_without_terminal_confirmation(self):
        request = bridge.initialize(self.repo)
        (request / "task.md").write_text("A real task\n")
        with patch.object(personal, "_require_executable"), \
             patch.object(personal, "_check_codex_layer"), \
             patch.object(personal, "_run_provider", side_effect=AssertionError("provider called")), \
             patch.object(sys.stdin, "isatty", return_value=False):
            code, _, error = self.call(["plan", "--request", str(request)])
        self.assertEqual(code, 2)
        self.assertIn("interactive terminal", error)
        self.assertFalse((request / "run/plan.md").exists())

    def test_inspect_handles_empty_diff_from_failed_worker(self):
        request = bridge.initialize(self.repo)
        (request / "task.md").write_text("fixture\n")
        self.assertEqual(self.call(["plan", "--request", str(request), "--dry-run"])[0], 0)
        run = request / "run"
        (run / "changes.patch").write_bytes(b"")
        code, output, _ = self.call(["inspect", "--run-dir", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("Implementation Plan", output)
        self.assertIn("changes.patch", output)

    def test_installer_refuses_overwrite(self):
        script = personal.CONTROLLER_ROOT / "scripts/install-opencode-command.py"
        env = dict(os.environ, XDG_CONFIG_HOME=str(self.root / "config"))
        first = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        file = self.root / "config/opencode/commands/orches.md"
        contents = file.read_text()
        self.assertIn(str(bridge.BRIDGE), contents)
        second = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
        self.assertNotEqual(second.returncode, 0)
        self.assertEqual(file.read_text(), contents)

    def test_worker_does_not_inherit_parent_config(self):
        environment = personal._provider_env({
            "XDG_CONFIG_HOME": "/isolated",
            "OPENCODE_CONFIG_DIR": "/isolated/opencode",
            "OPENCODE_DISABLE_PROJECT_CONFIG": "true",
        })
        self.assertEqual(environment["OPENCODE_DISABLE_PROJECT_CONFIG"], "true")
        self.assertNotIn("OPENCODE_CONFIG_CONTENT", environment)
        self.assertIn("--standalone", personal._opencode_command("worker", "run"))


if __name__ == "__main__":
    unittest.main()
