"""Namespace-backed behavioral tests for the real synthetic IPC Worker."""
from __future__ import annotations

import hashlib
import errno
import json
import os
import signal
import subprocess
import sys
import threading
import time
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
        self.assertEqual(result["supervision"]["termination_attempts"], [])
        self.assertTrue(all(state == "verified" for state in result["cleanup_states"].values()))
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
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertEqual(result["checks"]["process_cleanup"], "blocked")

    def test_surviving_process_group_blocks_success(self):
        with patch.object(network_smoke, "_process_group_gone", return_value=False):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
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
                    result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
                self.assertNotEqual(result["status"], "passed")
                self.assertTrue(all(sock.fileno() == -1 for sock in created))
                # Each smoke persists once; use a fresh evaluation for the next case.
                self.name += "a"
                layout.prepare(self.name)

    def test_socketpair_failure_releases_listeners_and_root(self):
        with patch.object(network_smoke.socket, "socketpair", side_effect=OSError("injected")):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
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
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(result["evidence"]["cleanup"]["socketpair_endpoints_closed"])
        self.assertTrue(result["evidence"]["cleanup"]["listener_threads_stopped"])

    def test_namespace_launch_failure_releases_resources(self):
        with patch.object(network_smoke.subprocess, "Popen", side_effect=OSError("injected")):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertNotEqual(result["status"], "passed")
        cleanup = result["evidence"]["cleanup"]
        for key in ("ipc_thread_stopped", "socketpair_endpoints_closed",
                    "listener_threads_stopped", "listener_sockets_closed", "sandbox_root_removed"):
            self.assertTrue(cleanup[key], key)

    def test_expired_evaluation_deadline_prevents_child_launch(self):
        with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0), \
             patch.object(network_smoke.subprocess, "Popen") as launch:
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        launch.assert_not_called()
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(result["evidence"]["cleanup"]["socketpair_endpoints_closed"])
        self.assertTrue(result["evidence"]["cleanup"]["listener_threads_stopped"])

    def test_listener_thread_start_failure_releases_socket(self):
        with patch.object(network_smoke._ListenerThread, "start", side_effect=RuntimeError("injected")):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(result["evidence"]["cleanup"]["listener_sockets_closed"])

    def test_listener_survival_diagnostic_blocks_success(self):
        with patch.object(network_smoke._ListenerThread, "is_alive", return_value=True):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertIn("listener_threads_stopped_unverified", result["blockers"])

    def test_ipc_survival_diagnostic_blocks_success(self):
        original = network_smoke.threading.Thread.is_alive
        def alive(thread):
            if not isinstance(thread, network_smoke._ListenerThread):
                return True
            return original(thread)
        with patch.object(network_smoke.threading.Thread, "is_alive", alive):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertIn("ipc_thread_stopped_unverified", result["blockers"])

    def test_live_ipc_thread_exhausts_bounded_cleanup_grace(self):
        original = network_smoke.threading.Thread.start
        release = threading.Event()
        started = []
        def start(thread):
            if not isinstance(thread, network_smoke._ListenerThread):
                thread._target = release.wait
                thread._args = ()
            original(thread)
            started.append(thread)
        try:
            before = time.monotonic()
            with patch.object(network_smoke, "CLEANUP_GRACE_SECONDS", 0.15), \
                 patch.object(network_smoke.threading.Thread, "start", start), \
                 patch.object(network_smoke.subprocess, "Popen", side_effect=OSError("injected")):
                result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
            self.assertEqual(result["status"], "cleanup_failed")
            self.assertFalse(result["evidence"]["cleanup"]["ipc_thread_stopped"])
            self.assertLess(time.monotonic() - before, 1.5)
            self.assertTrue(any(t.is_alive() for t in started
                                if not isinstance(t, network_smoke._ListenerThread)))
        finally:
            release.set()
            for thread in started:
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())

    def test_blocked_child_launch_is_preempted_by_supervisor(self):
        entered_read, entered_write = os.pipe()
        os.set_blocking(entered_read, False)
        def slow_launch(*args, **kwargs):
            os.write(entered_write, b"x")
            time.sleep(5)
            raise OSError("injected stalled launch")
        before = time.monotonic()
        try:
            with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0.3), \
                 patch.object(network_smoke.subprocess, "Popen", side_effect=slow_launch):
                result = network_smoke.network_smoke(self.name)
            self.assertEqual(os.read(entered_read, 1), b"x")
            self.assertLess(time.monotonic() - before, 2)
            self.assertEqual(result["status"], "timeout")
            self.assertEqual(result["supervision"]["evaluation_process_stopped"], "verified")
            self.assertIn("term", result["supervision"]["termination_attempts"])
            self.assertEqual(result["supervision"]["namespace_descendants"], "unverified")
            self.assertEqual(result["cleanup"], "unverified")
        finally:
            os.close(entered_read)
            os.close(entered_write)

    def test_real_launcher_exists_before_pid_publication(self):
        """Reproduce the current ownership gap, not a containment success."""
        witness_read, witness_write = os.pipe()
        original = network_smoke.subprocess.Popen
        launcher_pid = None
        def delayed_publication(*args, **kwargs):
            proc = original(
                ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
                 "--pid", "--fork", "--kill-child=KILL", sys.executable, "-c",
                 "import time; time.sleep(30)"],
                **kwargs,
            )
            # This test-only witness is independent of the evaluation's
            # Popen return; the production supervisor has no such witness.
            os.write(witness_write, (str(proc.pid) + "\n").encode())
            time.sleep(5)
            return proc
        try:
            with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0.5), \
                 patch.object(network_smoke.subprocess, "Popen", side_effect=delayed_publication):
                result = network_smoke.network_smoke(self.name)
            launcher_pid = int(os.read(witness_read, 64))
            self.assertEqual(result["status"], "timeout")
            self.assertEqual(result["supervision"]["evaluation_process_stopped"], "verified")
            self.assertEqual(result["supervision"]["namespace_descendants"], "unverified")
            # The launcher has not been reaped, and remains its own group/session.
            self.assertEqual(os.getpgid(launcher_pid), launcher_pid)
            self.assertEqual(os.getsid(launcher_pid), launcher_pid)
            self.assertNotEqual(launcher_pid, result["supervision"]["evaluation_pid"])
        finally:
            if launcher_pid is not None:
                try:
                    if os.getpgid(launcher_pid) == launcher_pid and os.getsid(launcher_pid) == launcher_pid:
                        os.killpg(launcher_pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            os.close(witness_read)
            os.close(witness_write)

    def test_unverified_supervisor_stop_cannot_pass(self):
        original = network_smoke._stop_evaluation
        def stop_without_verification(pid, ready, deadline):
            original(pid, ready, deadline)
            return False, ["injected_unverified"]
        def slow_launch(*args, **kwargs):
            time.sleep(5)
        with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0.3), \
             patch.object(network_smoke.subprocess, "Popen", side_effect=slow_launch), \
             patch.object(network_smoke, "_stop_evaluation", side_effect=stop_without_verification):
            result = network_smoke.network_smoke(self.name)
        try:
            self.assertEqual(result["status"], "cleanup_failed")
            self.assertEqual(result["cleanup_states"]["evaluation_process"], "unverified")
        finally:
            os.waitpid(result["supervision"]["evaluation_pid"], 0)

    def test_live_listener_survives_cleanup_grace(self):
        release_read, release_write = os.pipe()
        started_read, started_write = os.pipe()
        os.set_blocking(started_read, False)
        def run(listener):
            os.write(started_write, b"x")
            os.read(release_read, 1)
        try:
            before = time.monotonic()
            with patch.object(network_smoke, "CLEANUP_GRACE_SECONDS", 0.2), \
                 patch.object(network_smoke._ListenerThread, "run", run), \
                 patch.object(network_smoke.subprocess, "Popen", side_effect=OSError("injected")):
                result = network_smoke.network_smoke(self.name)
            self.assertEqual(os.read(started_read, 1), b"x")
            self.assertLess(time.monotonic() - before, 3)
            self.assertEqual(result["status"], "cleanup_failed")
            self.assertFalse(result["evidence"]["cleanup"]["listener_threads_stopped"])
            self.assertEqual(result["supervision"]["evaluation_process_stopped"], "verified")
        finally:
            os.write(release_write, b"x")
            for fd in (release_read, release_write, started_read, started_write):
                os.close(fd)

    def test_listener_close_failure_blocks_success(self):
        original = network_smoke._ListenerThread.stop
        def stop(listener):
            original(listener)
            raise OSError("injected after actual close")
        with patch.object(network_smoke._ListenerThread, "stop", stop):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertIn("listener_socket_close_failed", result["blockers"])

    def test_child_timeout_kills_owned_process_group(self):
        original = network_smoke.subprocess.Popen
        def launch(*args, **kwargs):
            return original([sys.executable, "-c", "import time; time.sleep(30)"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
        with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0.3), \
             patch.object(network_smoke.subprocess, "Popen", side_effect=launch):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "timeout", result)
        self.assertTrue(result["evidence"]["cleanup"]["process_group_gone"])
        self.assertEqual(result["cleanup"], "verified")

    def test_process_group_stop_failure_is_reported(self):
        original_popen = network_smoke.subprocess.Popen
        original_killpg = network_smoke.os.killpg
        children = []
        def launch(*args, **kwargs):
            proc = original_popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, start_new_session=True)
            children.append(proc)
            return proc
        def kill_then_fail(pgid, sig):
            original_killpg(pgid, sig)
            raise OSError("injected after actual kill")
        try:
            with patch.object(network_smoke, "HOST_TIMEOUT_SECONDS", 0.3), \
                 patch.object(network_smoke.subprocess, "Popen", side_effect=launch), \
                 patch.object(network_smoke.os, "killpg", side_effect=kill_then_fail):
                result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
            self.assertEqual(result["status"], "cleanup_failed")
            self.assertIn("process_group_stop_failed", result["blockers"])
        finally:
            for proc in children:
                proc.communicate(timeout=2)

    def test_parent_shutdown_failure_is_reported(self):
        original = network_smoke.socket.socketpair
        class Endpoint:
            def __init__(self, sock):
                self.sock = sock
            def __getattr__(self, name):
                return getattr(self.sock, name)
            def shutdown(self, how):
                raise OSError(errno.EIO, "injected shutdown failure")
        def pair(*args, **kwargs):
            parent, child = original(*args, **kwargs)
            return Endpoint(parent), child
        with patch.object(network_smoke.socket, "socketpair", side_effect=pair):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertIn("parent_socket_shutdown_failed", result["blockers"])

    def test_endpoint_close_failure_is_reported(self):
        original = network_smoke.socket.socketpair
        class Endpoint:
            def __init__(self, sock):
                self.sock = sock
                self.calls = 0
            def __getattr__(self, name):
                return getattr(self.sock, name)
            def close(self):
                self.calls += 1
                self.sock.close()
                if self.calls > 1:
                    raise OSError("injected after actual close")
        def pair(*args, **kwargs):
            parent, child = original(*args, **kwargs)
            return parent, Endpoint(child)
        with patch.object(network_smoke.socket, "socketpair", side_effect=pair):
            result = network_smoke._network_smoke_inner(self.name, time.monotonic() + network_smoke.HOST_TIMEOUT_SECONDS)
        self.assertEqual(result["status"], "cleanup_failed")
        self.assertIn("socket_endpoint_close_failed", result["blockers"])


class SupervisorTerminationTests(unittest.TestCase):
    @unittest.skipUnless(NAMESPACE_AVAILABLE, "Linux unprivileged namespaces unavailable")
    def test_unshare_fork_inherits_group_without_new_session(self):
        # The temporary evaluation owns a session. It observes both host PIDs
        # while the real namespace child is alive, then reaps its launcher.
        program = r'''
import json, os, subprocess, sys, time
def ppid(pid):
    with open("/proc/%d/status" % pid) as f:
        return int(next(line.split()[1] for line in f if line.startswith("PPid:")))
p = subprocess.Popen(
    ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
     "--pid", "--fork", "--kill-child=KILL", sys.executable, "-u", "-c",
     "import time; print('ready', flush=True); time.sleep(5)"],
    stdout=subprocess.PIPE, text=True)
try:
    assert p.stdout.readline().strip() == "ready"
    with open("/proc/%d/task/%d/children" % (p.pid, p.pid)) as f:
        child = int(f.read().strip())
    print(json.dumps({"evaluation": [os.getpid(), os.getpgid(0), os.getsid(0)],
                      "launcher": [p.pid, os.getpgid(p.pid), os.getsid(p.pid)],
                      "child": [child, os.getpgid(child), os.getsid(child)],
                      "launcher_parent": ppid(p.pid), "child_parent": ppid(child)}))
finally:
    p.kill()
    p.wait(timeout=3)
'''
        result = subprocess.run([sys.executable, "-c", program], start_new_session=True,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        ids = json.loads(result.stdout)
        evaluation, launcher, child = ids["evaluation"], ids["launcher"], ids["child"]
        self.assertEqual(evaluation[0], evaluation[1])
        self.assertEqual(evaluation[0], evaluation[2])
        self.assertEqual(launcher[1:], evaluation[1:])
        self.assertEqual(child[1:], evaluation[1:])
        self.assertEqual(len({evaluation[0], launcher[0], child[0]}), 3)
        self.assertEqual(ids["launcher_parent"], evaluation[0])
        self.assertEqual(ids["child_parent"], launcher[0])

    def test_new_session_escapes_inherited_group(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            start_new_session=True,
        )
        try:
            self.assertEqual(os.getpgid(proc.pid), proc.pid)
            self.assertEqual(os.getsid(proc.pid), proc.pid)
            self.assertNotEqual(os.getpgrp(), proc.pid)
        finally:
            proc.terminate()
            proc.wait(timeout=2)

    def test_owned_child_ignores_term_then_is_killed(self):
        read_fd, write_fd = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.setsid()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            os.write(write_fd, b"ready")
            while True:
                signal.pause()
        os.close(write_fd)
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        reaped = False
        try:
            self.assertEqual(os.read(read_fd, 5), b"ready")
            stopped, attempts = network_smoke._stop_evaluation(pid, True, time.monotonic() + 2)
            self.assertTrue(stopped)
            self.assertEqual(attempts, ["term", "kill"])
            self.assertIsNone(unrelated.poll())
            os.waitpid(pid, 0)
            reaped = True
        finally:
            os.close(read_fd)
            if not reaped:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            unrelated.terminate()
            unrelated.wait(timeout=2)

    def test_failed_signals_do_not_report_termination(self):
        read_fd, write_fd = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.setsid()
            os.write(write_fd, b"ready")
            while True:
                signal.pause()
        os.close(write_fd)
        try:
            self.assertEqual(os.read(read_fd, 5), b"ready")
            with patch.object(network_smoke.os, "killpg", side_effect=PermissionError("injected")):
                stopped, attempts = network_smoke._stop_evaluation(pid, True, time.monotonic() + 0.1)
            self.assertFalse(stopped)
            self.assertIn("term_failed", attempts)
        finally:
            os.close(read_fd)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


if __name__ == "__main__":
    unittest.main()
