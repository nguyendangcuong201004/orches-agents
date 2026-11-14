"""Owned synthetic network isolation + controlled IPC test inside a private Linux namespace."""
from __future__ import annotations

import json
import os
import errno
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from ..isolation.launcher import ENV as HOST_ENV
from ..isolation.launcher import PYTHON, UNSHARE
from ..pilot import harness
from . import contract, identity, layout, network, startup

CHILD = Path(__file__).with_name("sandbox_network.py")
HOST_TIMEOUT_SECONDS = 120
CLEANUP_GRACE_SECONDS = 8.0
APPROVED_PORT = 18999
UNAPPROVED_PORT = 18998
CAO_PORT = 19889


def _result(status: str) -> dict[str, Any]:
    return {
        "status": status, "runtime_allowed": False, "candidate_started": False,
        "scope": "synthetic_network_isolation_and_controlled_ipc",
        "checks": dict.fromkeys((
            "namespace_support", "network_namespace", "loopback_only",
            "egress_blocked", "direct_host_connect_denial", "descriptor_isolation",
            "approved_synthetic_ipc", "unauthorized_ipc_denial", "process_cleanup",
        ), "unverified"),
        "actual_model_calls": 0, "provider_processes_started": 0,
        "agent_sessions_created": 0, "blockers": [], "evidence": None,
        "cleanup": "not_started",
    }


def _ports_closed(ports: tuple[int, ...], deadline: float | None = None) -> bool:
    """Return True when no TCP listener accepts on any synthetic port."""
    for port in ports:
        remaining = 0.5 if deadline is None else min(0.5, deadline - time.monotonic())
        if remaining <= 0:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=remaining):
                return False
        except OSError as exc:
            if exc.errno == errno.ECONNREFUSED:
                continue
            return False
    return True


def _process_group_gone(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except (PermissionError, OSError):
        return False
    return False


class _ListenerThread(threading.Thread):
    def __init__(self, port: int, response: bytes) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.response = response
        self.requests = 0
        self.sock = network.synthetic_listener(port)
        try:
            self.sock.settimeout(0.5)
        except BaseException:
            self.sock.close()
            raise
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                try:
                    conn.recv(4096)
                    self.requests += 1
                except OSError:
                    pass
                conn.sendall(self.response)
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        self.sock.close()


def network_smoke(name: str) -> dict[str, Any]:
    report = _result("blocked")
    # Preconditions: layout valid + namespace tool available.
    try:
        directory = layout._root_path(name)
        env = layout.environment(directory)
        if not layout.validate(directory, env):
            report["blockers"] = ["evaluation_layout_invalid_or_unprepared"]
            return report
    except (OSError, ValueError, TypeError, KeyError):
        report["blockers"] = ["evaluation_layout_invalid_or_unprepared"]
        return report
    if not os.path.isfile(UNSHARE) or not os.path.isfile(PYTHON):
        report["blockers"] = ["namespace_support_unavailable"]
        report["checks"]["namespace_support"] = "blocked"
        return report

    evaluation_deadline = time.monotonic() + HOST_TIMEOUT_SECONDS
    def check_deadline() -> None:
        if time.monotonic() >= evaluation_deadline:
            raise TimeoutError("evaluation deadline")

    listeners: list[_ListenerThread] = []
    pairs: list[tuple[socket.socket, socket.socket]] = []
    threads: list[threading.Thread] = []
    ipc_thread_done: list[threading.Event] = []
    root = Path(directory / "sandbox-root")
    root_owned = False
    def ipc_loop(parent_end, done):
        framed = network.FramedConnection(parent_end)
        try:
            while not framed.failed and time.monotonic() < evaluation_deadline:
                network.handle_ipc_connection(parent_end, approved_listener=("127.0.0.1", APPROVED_PORT),
                                              timeout=5.0, framed=framed,
                                              evaluation_deadline=evaluation_deadline)
        finally:
            parent_end.close()
            done.set()

    proc: subprocess.Popen[str] | None = None
    try:
        for port, response in ((APPROVED_PORT, b"SYNTHETIC_IPC_OK\n"),
                               (UNAPPROVED_PORT, b"UNAPPROVED\n"),
                               (CAO_PORT, b"CAO_LIKE\n")):
            check_deadline()
            listener = _ListenerThread(port, response)
            listeners.append(listener)
            check_deadline()
            listener.start()
        check_deadline()
        if root.exists():
            report["blockers"] = ["sandbox_root_not_pristine"]
            return report
        root.mkdir(mode=0o700)
        root_owned = True
        check_deadline()
        for _ in range(7):
            check_deadline()
            pair = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            pairs.append(pair)
            done = threading.Event()
            ipc_thread_done.append(done)
            thread = threading.Thread(target=ipc_loop, args=(pair[0], done), daemon=True)
            threads.append(thread)
            check_deadline()
            thread.start()
        if time.monotonic() >= evaluation_deadline:
            report["status"] = "timeout"
            report["blockers"] = ["network_test_host_timeout"]
            return report
        fd_numbers = [child.fileno() for _, child in pairs]
        config = {
            "root": str(root),
            "host_net": os.readlink("/proc/self/ns/net"),
            "host_mnt": os.readlink("/proc/self/ns/mnt"),
            "host_user": os.readlink("/proc/self/ns/user"),
            "ipc_fds": fd_numbers,
            "approved_port": APPROVED_PORT,
            "unapproved_port": UNAPPROVED_PORT,
            "cao_port": CAO_PORT,
        }
        report["candidate_started"] = True
        check_deadline()
        proc = subprocess.Popen(
            [UNSHARE, "--user", "--map-root-user", "--mount", "--net", "--pid",
             "--fork", "--kill-child=KILL", PYTHON, "-I", "-B", str(CHILD)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=HOST_ENV, cwd=str(directory), close_fds=True,
            pass_fds=tuple(fd_numbers), start_new_session=True,
        )
        check_deadline()
        for _, child_end in pairs:
            child_end.close()
        try:
            stdout, _stderr = proc.communicate(json.dumps(config),
                                               timeout=max(0, evaluation_deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            report["status"] = "timeout"
            report["blockers"] = ["network_test_host_timeout"]
            return report
        except KeyboardInterrupt:
            report["status"] = "interrupted"
            report["blockers"] = ["interrupted"]
            return report
        report["candidate_started"] = False
        check_deadline()
        try:
            data = json.loads(stdout.strip().splitlines()[-1] if stdout.strip() else "")
        except (ValueError, IndexError):
            data = {}
        report["evidence"] = {
            "ipc_denials": data.get("ipc_denials"),
            "ipc_response": data.get("ipc_response"),
            "approved_forwarded_count": listeners[0].requests,
            "direct_denied_approved": data.get("direct_denied_approved"),
            "direct_denied_unapproved": data.get("direct_denied_unapproved"),
            "direct_denied_cao": data.get("direct_denied_cao"),
            "ipv6_denied": data.get("ipv6_denied"),
        }

        # interpret
        checks = report["checks"]
        if data.get("setup") == "ok":
            if data.get("namespaces") is True:
                checks["namespace_support"] = "verified"
                checks["network_namespace"] = "verified"
            if data.get("loopback_only") is True:
                checks["loopback_only"] = "verified"
            if data.get("egress_blocked") is True:
                checks["egress_blocked"] = "verified"
            denials_all = (
                data.get("direct_denied_approved") is True
                and data.get("direct_denied_unapproved") is True
                and data.get("direct_denied_cao") is True
                and data.get("ipv6_denied") is True
            )
            if denials_all:
                checks["direct_host_connect_denial"] = "verified"
            if data.get("descriptor_isolation") is True:
                checks["descriptor_isolation"] = "verified"
            if data.get("ipc_approved") is True:
                checks["approved_synthetic_ipc"] = "verified"
            ipc_denials = data.get("ipc_denials", {})
            expected_denials = {"unknown_operation", "unknown_target", "recoverable_reuse",
                                "invalid_utf8", "invalid_json", "invalid_schema", "extra_field",
                                "oversized", "invalid_framing"}
            if (isinstance(ipc_denials, dict) and set(ipc_denials) == expected_denials
                    and all(v is True for v in ipc_denials.values())
                    and listeners[0].requests == 2):
                checks["unauthorized_ipc_denial"] = "verified"

        # cleanup check: root removed? child namespace gone; check process gone
        checks["process_cleanup"] = "unverified"

        required = ("namespace_support", "network_namespace", "loopback_only",
                    "egress_blocked", "direct_host_connect_denial", "descriptor_isolation",
                    "approved_synthetic_ipc", "unauthorized_ipc_denial")
        check_deadline()
        if all(checks[k] == "verified" for k in required) and proc.returncode == 0:
            report["status"] = "pending_cleanup"
            report["blockers"] = []
        else:
            report["status"] = "blocked"
            report["blockers"] = sorted(k for k in required if checks[k] != "verified") or ["sandbox_evidence_incomplete"]
        return report
    except TimeoutError:
        report["status"] = "timeout"
        report["blockers"] = ["network_test_host_timeout"]
        return report
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError, RuntimeError):
        report["status"] = "isolation_setup_failed"
        report["candidate_started"] = bool(proc)
        report["blockers"] = ["isolation_setup_failed"]
        return report
    finally:
        cleanup_errors = False
        cleanup_reasons: list[str] = []
        cleanup_deadline = time.monotonic() + CLEANUP_GRACE_SECONDS
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate(timeout=max(0, cleanup_deadline - time.monotonic()))
            except ProcessLookupError:
                pass
            except (OSError, subprocess.SubprocessError):
                cleanup_errors = True
                cleanup_reasons.append("process_group_stop_failed")
        report["candidate_started"] = proc is not None and proc.poll() is None
        for parent_end, child_end in pairs:
            try:
                parent_end.shutdown(socket.SHUT_RDWR)
            except OSError as exc:
                if exc.errno not in (errno.ENOTCONN, errno.EBADF):
                    cleanup_errors = True
                    cleanup_reasons.append("parent_socket_shutdown_failed")
            for end in (parent_end, child_end):
                try:
                    end.close()
                except OSError:
                    cleanup_errors = True
                    cleanup_reasons.append("socket_endpoint_close_failed")
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=max(0, cleanup_deadline - time.monotonic()))
        for t in listeners:
            try:
                t.stop()
            except OSError:
                cleanup_errors = True
                cleanup_reasons.append("listener_socket_close_failed")
        for t in listeners:
            if t.ident is not None:
                t.join(timeout=max(0, cleanup_deadline - time.monotonic()))
        if root_owned and root.exists():
            try:
                root.rmdir()
                if report.get("cleanup") != "failed":
                    report["cleanup"] = "verified"
            except OSError:
                report["cleanup"] = "failed"
                report["status"] = "cleanup_failed"
        # Complete cleanup requires: child exit, namespace root gone,
        # listeners stopped, and no surviving evaluation-owned sockets.
        listener_stopped = all(not t.is_alive() for t in listeners)
        listeners_closed = all(t.sock.fileno() == -1 for t in listeners)
        sockets_gone = _ports_closed(tuple(t.port for t in listeners), cleanup_deadline)
        endpoints_closed = all(end.fileno() == -1 for pair in pairs for end in pair)
        group_gone = proc is None or _process_group_gone(proc.pid)
        if report.get("evidence") is None:
            report["evidence"] = {}
        report["evidence"]["cleanup"] = {
                "child_exited": proc is None or proc.poll() is not None,
                "process_group_gone": group_gone,
                "ipc_thread_stopped": all(not t.is_alive() and done.is_set()
                                          for t, done in zip(threads, ipc_thread_done)),
                "socketpair_endpoints_closed": endpoints_closed,
                "listener_threads_stopped": listener_stopped,
                "listener_sockets_closed": listeners_closed,
                "ports_closed": sockets_gone,
                 "sandbox_root_removed": not root_owned or not root.exists(),
            }
        for key, value in report["evidence"]["cleanup"].items():
            if not value:
                cleanup_reasons.append(key + "_unverified")
        report["evidence"]["cleanup_failures"] = sorted(set(cleanup_reasons))
        if (not cleanup_errors and listener_stopped and sockets_gone
                and all(not t.is_alive() and (t.ident is None or done.is_set())
                        for t, done in zip(threads, ipc_thread_done))
                and endpoints_closed and listeners_closed and group_gone
                and (proc is None or proc.poll() is not None)
                and (not root_owned or not root.exists())):
            report["cleanup"] = "verified"
            report["checks"]["process_cleanup"] = "verified"
            if report["status"] == "pending_cleanup":
                report["status"] = "passed"
        else:
            report["checks"]["process_cleanup"] = "blocked"
            report["cleanup"] = "failed"
            report["status"] = "cleanup_failed"
            report["blockers"].append("process_cleanup")
            report["blockers"].extend(sorted(set(cleanup_reasons)))
        try:
            with (directory / "logs/network-smoke.json").open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(report, sort_keys=True) + "\n")
        except OSError:
            report["blockers"].append("sanitized_report_write_failed")
            if report["status"] != "cleanup_failed":
                report["status"] = "blocked"


# expose child path for tests
CHILD_PATH = CHILD
