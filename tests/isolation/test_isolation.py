"""Only synthetic fixtures; namespace tests require Linux unprivileged namespaces."""
from __future__ import annotations

import dataclasses
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from orches_controller.isolation import launcher
from orches_controller.pilot import harness
from orches_controller.pilot.__main__ import main as pilot_main


def namespace_available():
    try:
        return subprocess.run(
            ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
             "--pid", "--fork", "--kill-child=KILL", "/usr/bin/true"],
            env=launcher.ENV, capture_output=True, timeout=10, check=False,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class IsolationTests(unittest.TestCase):
    def setUp(self):
        (harness.PROJECT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="isolation-test-")
        self.root_patch = patch.object(harness, "ROOT", Path(self.temp.name) / "pilots")
        self.root_patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)
        harness.prepare("test")
        self.spec = launcher.IsolationSpec("test")

    def test_policy_rejects_untrusted_parameters(self):
        changes = [
            {"executable": "/bin/sh"}, {"arguments": ("-c", "anything")},
            {"environment": ("HOME", "PATH", "TMPDIR", "TOKEN")},
            {"mount_sources": ("/",)}, {"network_policy": "host"},
            {"filesystem_policy": "host"}, {"timeout_seconds": 60},
            {"fixture": "unknown"}, {"pilot_name": "../other"}, {"file_bytes": 2},
        ]
        for change in changes:
            with self.subTest(change=change):
                result = launcher.launch(dataclasses.replace(self.spec, **change))
                self.assertEqual(result["status"], "policy_rejected")
                self.assertFalse(result["runtime_allowed"])

    def test_unexpected_content_and_workspace_symlink_rejected(self):
        _, repo = harness._paths("test")
        (repo / "unexpected").write_text("synthetic", encoding="utf-8")
        self.assertEqual(launcher.launch(self.spec)["status"], "policy_rejected")
        (repo / "unexpected").unlink()
        (repo / "normalizer.py").unlink()
        (repo / "normalizer.py").symlink_to("README.md")
        self.assertEqual(launcher.launch(self.spec)["status"], "policy_rejected")

    def test_missing_namespace_tool_fails_without_fallback(self):
        with patch.object(launcher, "UNSHARE", "/nonexistent/unshare"):
            result = launcher.launch(self.spec)
        self.assertEqual(result["status"], "isolation_setup_failed")
        self.assertEqual(result["checks"]["namespace_support"], "blocked")

    def test_namespace_command_failure_never_falls_back(self):
        with patch.object(launcher, "UNSHARE", "/usr/bin/false"):
            result = launcher.launch(self.spec)
        self.assertEqual(result["status"], "isolation_setup_failed")
        self.assertEqual(result["checks"]["namespace_support"], "blocked")
        self.assertFalse(result["runtime_allowed"])

    def test_owned_process_group_only(self):
        proc = Mock()
        proc.pid = 123456
        with patch.object(launcher.os, "killpg") as kill:
            self.assertTrue(launcher._stop(proc))
        kill.assert_called_once_with(123456, launcher.signal.SIGKILL)
        proc.communicate.assert_called_once_with(timeout=5)

    @unittest.skipUnless(namespace_available(), "Linux unprivileged namespaces unavailable")
    def test_real_filesystem_network_and_fd_boundary(self):
        result = launcher.launch(self.spec)
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(result["host_listener_positive_control"], "verified")
        for dimension in ("namespace_support", "restricted_filesystem", "workspace_access",
                          "host_file_denial", "network_namespace", "host_listener_denial",
                          "file_descriptor_isolation", "resource_limiting", "process_lifecycle"):
            self.assertEqual(result["checks"][dimension], "verified", dimension)
        for dimension in ("provider_egress_policy", "authentication_isolation",
                          "cao_api_boundary", "reviewer_isolation"):
            self.assertEqual(result["checks"][dimension], "unverified", dimension)
        self.assertEqual(result["cleanup"], "verified")
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        home, _ = harness._paths("test")
        run = next(home.glob("isolation-*"))
        self.assertEqual((run / "workspace/result.txt").read_text(), "synthetic output\n")
        self.assertTrue((run / "workspace/escape").is_symlink())
        self.assertFalse((run / "root").exists())

    @unittest.skipUnless(namespace_available(), "Linux unprivileged namespaces unavailable")
    def test_program_failure_signal_and_timeout(self):
        for fixture, expected in (("fail", "program_failed"), ("signal", "signal_terminated"),
                                  ("timeout", "timeout")):
            with self.subTest(fixture=fixture):
                result = launcher.launch(dataclasses.replace(self.spec, fixture=fixture))
                self.assertEqual(result["status"], expected, result)
                self.assertEqual(result["checks"]["process_lifecycle"], "verified")
                self.assertEqual(result["cleanup"], "verified")

    @unittest.skipUnless(namespace_available(), "Linux unprivileged namespaces unavailable")
    def test_deterministic_report_and_fixed_executables(self):
        real = subprocess.Popen
        commands = []

        def check(args, *pos, **kwargs):
            commands.append(args)
            self.assertIn(args[0], ("/usr/bin/git", "/usr/bin/findmnt", launcher.UNSHARE))
            self.assertFalse(kwargs.get("shell", False))
            return real(args, *pos, **kwargs)

        with patch("subprocess.Popen", side_effect=check):
            first = launcher.launch(self.spec)
            second = launcher.launch(self.spec)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "success")
        command = next(item for item in commands if item[0] == launcher.UNSHARE)
        self.assertIn(launcher.PYTHON, command)
        self.assertFalse(any("opencode" in str(item) or "codex" in str(item) for item in command))

    @unittest.skipUnless(namespace_available(), "Linux unprivileged namespaces unavailable")
    def test_cleanup_failure_not_reported_as_success(self):
        with patch.object(Path, "rmdir", side_effect=OSError("fixture")):
            result = launcher.launch(self.spec)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertEqual(result["cleanup"], "failed")

    def test_model_routing_is_unchanged(self):
        worker = harness.policy()["roles"]["worker"]
        self.assertEqual(worker["model"], "opencode/deepseek-v4.1-flash-free#max")
        self.assertEqual(worker["reasoning"], "max")
        self.assertEqual(worker["provider"], "opencode_cli")

    @unittest.skipUnless(namespace_available(), "Linux unprivileged namespaces unavailable")
    def test_pilot_readiness_smoke_keeps_live_blocked(self):
        args = ["pilot", "readiness", "--name", "test", "--isolation-smoke"]
        output = io.StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(output):
            status = pilot_main()
        result = json.loads(output.getvalue())
        self.assertEqual(status, 1)
        self.assertFalse(result["runtime_allowed"])
        self.assertFalse(result["live_ready"])
        self.assertEqual(result["checks"]["worker_isolation"], "blocked")
        self.assertEqual(result["checks"]["reviewer_isolation"], "blocked")
        self.assertEqual(result["isolation_smoke_status"], "success")
        self.assertEqual(result["isolation_checks"]["host_listener_denial"], "verified")
        self.assertEqual(result["isolation_checks"]["provider_egress_policy"], "unverified")


if __name__ == "__main__":
    unittest.main()
