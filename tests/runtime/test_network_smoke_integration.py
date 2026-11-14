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


if __name__ == "__main__":
    unittest.main()
