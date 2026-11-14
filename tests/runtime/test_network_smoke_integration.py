"""Namespace-backed behavioral tests for the real synthetic IPC Worker."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orches_controller.pilot import harness
from orches_controller.runtime import layout, network_smoke

NAMESPACE_AVAILABLE = subprocess.run(
    ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
     "--pid", "--fork", "--kill-child=KILL", "/usr/bin/true"],
    capture_output=True, timeout=10,
).returncode == 0


@unittest.skipUnless(NAMESPACE_AVAILABLE, "Linux unprivileged namespaces unavailable")
class NetworkSmokeIntegrationTests(unittest.TestCase):
    def setUp(self):
        (harness.PROJECT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=harness.PROJECT / "tmp", prefix="net-smoke-")
        self.addCleanup(self.temp.cleanup)
        self.root_patch = patch.object(layout, "ROOT", Path(self.temp.name) / "evaluation")
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.name = "integration-" + hashlib.sha256(os.urandom(8)).hexdigest()[:8]
        layout.prepare(self.name)

    def test_real_worker_direct_denial_and_controlled_ipc(self):
        result = network_smoke.network_smoke(self.name)
        self.assertEqual(result["status"], "passed", result["blockers"])
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertEqual(result["candidate_started"], False)
        self.assertEqual(result["cleanup"], "verified")
        required = (
            "namespace_support", "network_namespace", "loopback_only",
            "egress_blocked", "direct_host_connect_denial", "descriptor_isolation",
            "approved_synthetic_ipc", "unauthorized_ipc_denial", "process_cleanup",
        )
        for dimension in required:
            self.assertEqual(result["checks"][dimension], "verified", dimension)
        self.assertTrue(all(result["evidence"]["cleanup"].values()))
        self.assertEqual(set(result["evidence"]["ipc_denials"]), {
            "unknown_operation", "unknown_target", "recoverable_reuse", "invalid_utf8",
            "invalid_json", "invalid_schema", "extra_field", "oversized", "invalid_framing",
        })
        self.assertTrue(all(result["evidence"]["ipc_denials"].values()))
        self.assertEqual(result["evidence"]["approved_forwarded_count"], 2)
        evidence = layout._root_path(self.name) / "logs" / "network-smoke.json"
        self.assertEqual(json.loads(evidence.read_text()), result)

    def test_cleanup_failure_cannot_pass(self):
        with patch.object(network_smoke, "_ports_closed", return_value=False):
            result = network_smoke.network_smoke(self.name)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertEqual(result["checks"]["process_cleanup"], "blocked")

    def test_surviving_process_group_blocks_success(self):
        with patch.object(network_smoke, "_process_group_gone", return_value=False):
            result = network_smoke.network_smoke(self.name)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertFalse(result["evidence"]["cleanup"]["process_group_gone"])

    def test_evidence_write_failure_blocks_success(self):
        original = Path.open
        def open_with_failure(path, *args, **kwargs):
            if path.name == "network-smoke.json":
                raise OSError("injected evidence failure")
            return original(path, *args, **kwargs)
        with patch.object(Path, "open", open_with_failure):
            result = network_smoke.network_smoke(self.name)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("sanitized_report_write_failed", result["blockers"])

    def test_listener_bind_failures_release_previously_owned_sockets(self):
        original = network_smoke.network.synthetic_listener
        for fail_at in (1, 2, 3):
            with self.subTest(fail_at=fail_at):
                created = []
                def bind(port, response=b"OK\n"):
                    if len(created) + 1 == fail_at:
                        raise OSError("injected bind failure")
                    sock = original(port, response)
                    created.append(sock)
                    return sock
                with patch.object(network_smoke.network, "synthetic_listener", side_effect=bind):
                    result = network_smoke.network_smoke(self.name)
                self.assertNotEqual(result["status"], "passed")
                self.assertTrue(all(sock.fileno() == -1 for sock in created))
                # Each smoke persists once; use a fresh evaluation for the next case.
                self.name += "a"
                layout.prepare(self.name)

    def test_socketpair_failure_releases_listeners_and_root(self):
        with patch.object(network_smoke.socket, "socketpair", side_effect=OSError("injected")):
            result = network_smoke.network_smoke(self.name)
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(result["evidence"]["cleanup"]["listener_sockets_closed"])
        self.assertTrue(result["evidence"]["cleanup"]["listener_threads_stopped"])
        self.assertTrue(result["evidence"]["cleanup"]["sandbox_root_removed"])

    def test_ipc_thread_start_failure_closes_owned_endpoints(self):
        original = network_smoke.threading.Thread.start
        def start(thread):
            if not isinstance(thread, network_smoke._ListenerThread):
                raise RuntimeError("injected")
            return original(thread)
        with patch.object(network_smoke.threading.Thread, "start", start):
            result = network_smoke.network_smoke(self.name)
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(result["evidence"]["cleanup"]["socketpair_endpoints_closed"])
        self.assertTrue(result["evidence"]["cleanup"]["listener_threads_stopped"])

    def test_namespace_launch_failure_releases_resources(self):
        with patch.object(network_smoke.subprocess, "Popen", side_effect=OSError("injected")):
            result = network_smoke.network_smoke(self.name)
        self.assertNotEqual(result["status"], "passed")
        cleanup = result["evidence"]["cleanup"]
        for key in ("ipc_thread_stopped", "socketpair_endpoints_closed",
                    "listener_threads_stopped", "listener_sockets_closed", "sandbox_root_removed"):
            self.assertTrue(cleanup[key], key)

    def test_expired_evaluation_deadline_prevents_child_launch(self):
        with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0), \
             patch.object(network_smoke.subprocess, "Popen") as launch:
            result = network_smoke.network_smoke(self.name)
        launch.assert_not_called()
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(result["evidence"]["cleanup"]["socketpair_endpoints_closed"])
        self.assertTrue(result["evidence"]["cleanup"]["listener_threads_stopped"])

    def test_listener_thread_start_failure_releases_socket(self):
        with patch.object(network_smoke._ListenerThread, "start", side_effect=RuntimeError("injected")):
            result = network_smoke.network_smoke(self.name)
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(result["evidence"]["cleanup"]["listener_sockets_closed"])


if __name__ == "__main__":
    unittest.main()
