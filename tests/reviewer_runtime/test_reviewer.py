"""Reviewer synthetic boundary tests; never launch an AI session."""
from __future__ import annotations

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from orches_controller.isolation import launcher as worker
from orches_controller.pilot import harness
from orches_controller.pilot.__main__ import main as pilot_main
from orches_controller.reviewer_runtime import launcher, policy, snapshot


def namespaces_available():
    try:
        return subprocess.run(
            ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net", "--pid",
             "--fork", "--kill-child=KILL", "/usr/bin/true"],
            env=worker.ENV, capture_output=True, timeout=10, check=False,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class ReviewerTests(unittest.TestCase):
    def setUp(self):
        (harness.PROJECT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="review-test-")
        self.root_patch = patch.object(harness, "ROOT", Path(self.temp.name) / "pilots")
        self.root_patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)
        harness.prepare("test")
        self.manifest = harness.read_manifest("test")
        rules = harness.policy()
        result = harness.run("test", self.manifest, rules,
                             harness.synthetic_authorization(self.manifest, rules))
        self.assertEqual(result["status"], "passed")
        harness.save_report("test", result)

    def test_snapshot_copy_and_modified_snapshot_detection(self):
        evidence = snapshot.verify_pilot("test")
        destination = Path(self.temp.name) / "snapshot"
        snapshot.prepare_snapshot("test", destination, evidence)
        self.assertTrue(snapshot.verify_snapshot(destination, evidence))
        file = destination / "normalizer.py"
        destination.chmod(0o700)
        file.chmod(0o600)
        file.write_text("changed", encoding="utf-8")
        self.assertFalse(snapshot.verify_snapshot(destination, evidence))

    def test_snapshot_symlink_and_unexpected_file_rejected(self):
        evidence = snapshot.verify_pilot("test")
        destination = Path(self.temp.name) / "snapshot"
        snapshot.prepare_snapshot("test", destination, evidence)
        destination.chmod(0o700)
        (destination / "normalizer.py").unlink()
        (destination / "normalizer.py").symlink_to("/outside")
        self.assertFalse(snapshot.verify_snapshot(destination, evidence))
        with self.assertRaises(ValueError):
            snapshot.prepare_snapshot("test", destination, evidence)

    def test_source_symlink_and_unexpected_file_rejected(self):
        _, repo = harness._paths("test")
        (repo / "other").write_text("fixture")
        self.assertEqual(launcher.smoke("test")["review"]["verdict"], "blocked")
        (repo / "other").unlink()
        (repo / "normalizer.py").unlink()
        (repo / "normalizer.py").symlink_to("README.md")
        self.assertEqual(launcher.smoke("test")["review"]["verdict"], "blocked")

    def test_modified_source_content_is_blocked(self):
        _, repo = harness._paths("test")
        (repo / "normalizer.py").write_text("modified", encoding="utf-8")
        result = launcher.smoke("test")
        self.assertEqual(result["reason"], "invalid_evidence")
        self.assertEqual(result["review"]["verdict"], "blocked")

    def test_missing_evidence_and_invalid_revision_block(self):
        evidence = snapshot.verify_pilot("test")
        self.assertEqual(launcher.verdict(None, passed=True)["verdict"], "blocked")
        harness.prepare("no-evidence")
        self.assertEqual(launcher.smoke("no-evidence")["review"]["verdict"], "blocked")
        evidence["base_revision"] = "a" * 40
        self.assertEqual(launcher.verdict(evidence, passed=True)["verdict"], "blocked")
        self.manifest["target_base_revision"] = "a" * 40
        home, _ = harness._paths("test")
        (home / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        self.assertEqual(launcher.smoke("test")["reason"], "invalid_evidence")

    def test_verdict_contract_rejects_malformed_report(self):
        evidence = snapshot.verify_pilot("test")
        value = launcher.verdict(evidence, passed=True)
        self.assertTrue(launcher.validate_verdict(value, evidence, passed=True))
        value["verdict"] = "merge"
        self.assertFalse(launcher.validate_verdict(value, evidence, passed=True))
        self.assertFalse(launcher.validate_verdict({"verdict": "approved"}, evidence, passed=True))

    def test_policy_rejects_unexpected_capabilities(self):
        home = {"config.toml": "", "orches_reviewer.config.toml": policy.LAYER}
        self.assertTrue(policy.inspect_synthetic(home, {}, launcher.ARGS, policy.EXPECTED))
        for key, value in (("mcp_servers", ["fixture"]), ("plugins", ["fixture"]),
                           ("hooks", ["fixture"]), ("apps", ["fixture"]),
                           ("model", "another"), ("reasoning", "medium"),
                           ("sandbox", "workspace-write"), ("tool_grants", ["*"]),
                           ("delegation", True), ("launch_overrides", ["--yolo"])):
            item = copy.deepcopy(policy.EXPECTED)
            item[key] = value
            with self.subTest(key=key):
                self.assertFalse(policy.inspect_synthetic(home, {}, launcher.ARGS, item))
        for injected in ('[mcp_servers.fixture]\\ncommand = "true"\\n', 'model = "other"\\n'):
            bad = dict(home, **{"config.toml": injected})
            self.assertFalse(policy.inspect_synthetic(bad, {}, launcher.ARGS, policy.EXPECTED))
        self.assertFalse(policy.inspect_synthetic(home, {".codex/config.toml": "fixture"},
                                                  launcher.ARGS, policy.EXPECTED))
        for args in (["--yolo"], ["--profile", "missing"], launcher.ARGS + ["--yolo"]):
            self.assertFalse(policy.inspect_synthetic(home, {}, args, policy.EXPECTED))

    def test_independent_environment_rejects_extra_files(self):
        directory = Path(self.temp.name) / "env"
        launcher.make_environment(directory)
        self.assertTrue(launcher.inspect_environment(directory))
        (directory / "codex" / "plugins.toml").write_text("fixture")
        self.assertFalse(launcher.inspect_environment(directory))

    def test_hooks_and_trusted_project_configuration_rejected(self):
        home = {"config.toml": "", "orches_reviewer.config.toml": policy.LAYER}
        for path in (".codex/config.toml", "hooks.json", "plugins/plugin.json"):
            self.assertFalse(policy.inspect_synthetic(home, {path: "fixture"}, launcher.ARGS,
                                                      policy.EXPECTED))
        for name in ("hooks.json", "plugins", "apps.json"):
            directory = Path(self.temp.name) / ("env-" + name.replace(".", "-"))
            launcher.make_environment(directory)
            (directory / "xdg-config" / name).write_text("fixture")
            self.assertFalse(launcher.inspect_environment(directory))

    def test_missing_namespace_fails_closed(self):
        with patch.object(worker, "UNSHARE", "/nonexistent/unshare"):
            result = launcher.smoke("test")
        self.assertEqual(result["reason"], "namespace_unavailable")
        self.assertEqual(result["review"]["verdict"], "blocked")
        self.assertFalse(result["runtime_allowed"])

    def test_namespace_setup_failure_no_fallback(self):
        with patch.object(worker, "UNSHARE", "/usr/bin/false"):
            result = launcher.smoke("test")
        self.assertEqual(result["status"], "blocked")
        self.assertNotEqual(result["review"]["verdict"], "approved")

    @unittest.skipUnless(namespaces_available(), "Linux unprivileged namespaces unavailable")
    def test_readonly_snapshot_network_and_descriptor(self):
        result = launcher.smoke("test")
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["review"]["verdict"], "approved")
        self.assertTrue(launcher.validate_verdict(result["review"], snapshot.verify_pilot("test"), passed=True))
        self.assertEqual(result["host_listener_positive_control"], "verified")
        for key in ("immutable_snapshot_validation", "read_only_filesystem", "dedicated_codex_home",
                    "synthetic_mcp_inventory", "synthetic_plugin_hook_inventory", "network_namespace",
                    "host_local_denial", "process_lifecycle", "file_descriptor_isolation"):
            self.assertEqual(result["checks"][key], "verified", key)
        for key in ("authentication_isolation", "effective_live_mcp_isolation",
                    "real_provider_initialization", "codex_named_profile_contract"):
            self.assertEqual(result["checks"][key], "unverified", key)
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertEqual(result["cleanup"], "verified")

    @unittest.skipUnless(namespaces_available(), "Linux unprivileged namespaces unavailable")
    def test_program_failure_signal_timeout_and_cleanup(self):
        for fixture, reason in (("fail", "program_failed"), ("signal", "signal_terminated"),
                                ("timeout", "timeout")):
            with self.subTest(fixture=fixture):
                result = launcher.smoke("test", fixture=fixture)
                self.assertEqual(result["reason"], reason, result)
                self.assertEqual(result["review"]["verdict"], "blocked")
                self.assertEqual(result["cleanup"], "verified")
        with patch.object(Path, "rmdir", side_effect=OSError("fixture")):
            result = launcher.smoke("test")
        self.assertEqual(result["reason"], "cleanup_failed")
        self.assertEqual(result["review"]["verdict"], "blocked")

    @unittest.skipUnless(namespaces_available(), "Linux unprivileged namespaces unavailable")
    def test_fixed_executables_and_deterministic_report(self):
        real = subprocess.Popen
        calls = []

        def only_fixed(args, *pos, **kwargs):
            calls.append(args)
            self.assertIn(args[0], ("/usr/bin/git", "/usr/bin/findmnt", worker.UNSHARE))
            self.assertFalse(kwargs.get("shell", False))
            return real(args, *pos, **kwargs)

        with patch("subprocess.Popen", side_effect=only_fixed):
            first = launcher.smoke("test")
            second = launcher.smoke("test")
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "passed")
        self.assertTrue(any(item[0] == worker.UNSHARE for item in calls))

    @unittest.skipUnless(namespaces_available(), "Linux unprivileged namespaces unavailable")
    def test_readiness_cli_leaves_live_runtime_blocked(self):
        output = io.StringIO()
        args = ["pilot", "readiness", "--name", "test", "--reviewer-smoke"]
        with patch.object(sys, "argv", args), redirect_stdout(output):
            status = pilot_main()
        result = json.loads(output.getvalue())
        self.assertEqual(status, 1)
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["checks"]["reviewer_isolation"], "blocked")
        self.assertEqual(result["reviewer_smoke_status"], "passed")
        self.assertEqual(result["reviewer_checks"]["read_only_filesystem"], "verified")
        self.assertEqual(result["reviewer_checks"]["effective_live_mcp_isolation"], "unverified")

    @unittest.skipUnless(Path("/usr/bin/codex").is_file(), "Codex CLI not installed")
    def test_codex_synthetic_profile_and_inheritance_diagnostic(self):
        root = Path(self.temp.name) / "codex-probe"
        root.mkdir()
        for name in ("home", "codex", "project", "config", "cache", "data"):
            (root / name).mkdir()
        env = {"HOME": str(root / "home"), "CODEX_HOME": str(root / "codex"),
               "XDG_CONFIG_HOME": str(root / "config"), "XDG_CACHE_HOME": str(root / "cache"),
               "XDG_DATA_HOME": str(root / "data"), "PATH": "/usr/bin:/bin"}
        base = root / "codex/config.toml"
        layer = root / "codex/layer.config.toml"
        base.write_text('[mcp_servers.fixture]\ncommand = "/bin/true"\n')
        layer.write_text("mcp_servers = {}\n")

        def listed(*args):
            process = subprocess.run(["/usr/bin/codex", *args, "mcp", "list", "--json"],
                                     env=env, cwd=root / "project", capture_output=True,
                                     text=True, timeout=20, check=True)
            return json.loads(process.stdout)

        self.assertEqual([item["name"] for item in listed("--profile", "layer")], ["fixture"])
        self.assertFalse(listed("-c", "mcp_servers.fixture.enabled=false")[0]["enabled"])
        base.write_text("")
        layer.write_text('[mcp_servers.fixture]\ncommand = "/bin/true"\n')
        self.assertEqual([item["name"] for item in listed("--profile", "layer")], ["fixture"])
        self.assertEqual(listed("--profile", "missing"), [])
        layer.write_text('sandbox_mode = "read-only"\napproval_policy = "never"\n')
        for name, overrides, expected in (
            ("read-only", [], False),
            ("override", ["-c", 'sandbox_mode="workspace-write"'], True),
        ):
            source = f'from pathlib import Path; Path("canary-{name}").write_text("fixture")'
            result = subprocess.run(
                ["/usr/bin/codex", "--profile", "layer", *overrides, "sandbox", "--",
                 "/usr/bin/python3.13", "-I", "-B", "-c", source],
                env=env, cwd=root / "project", capture_output=True, text=True, timeout=20, check=False,
            )
            self.assertEqual((root / "project" / ("canary-" + name)).exists(), expected)
            self.assertEqual(result.returncode == 0, expected)


if __name__ == "__main__":
    unittest.main()
