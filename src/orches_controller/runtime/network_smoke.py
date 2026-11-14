"""Owned synthetic network isolation + controlled IPC test inside a private Linux namespace."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any

from ..isolation.launcher import ENV as HOST_ENV
from ..isolation.launcher import PYTHON, UNSHARE, _stop
from ..pilot import harness
from . import contract, identity, layout, network, startup

CHILD = Path(__file__).with_name("sandbox_network.py")
HOST_TIMEOUT_SECONDS = 120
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


def _ports_closed(ports: tuple[int, ...]) -> bool:
    """Return True when no TCP listener accepts on any synthetic port."""
    for port in ports:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return False
        except OSError:
            continue
    return True


class _ListenerThread(threading.Thread):
    def __init__(self, port: int, response: bytes) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.response = response
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(5)
        self.sock.settimeout(0.5)
        self._stop = False

    def run(self) -> None:
        while not self._stop:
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
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass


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

    # Host synthetic listeners
    approved_listener = _ListenerThread(APPROVED_PORT, b"SYNTHETIC_IPC_OK\n")
    unapproved_listener = _ListenerThread(UNAPPROVED_PORT, b"UNAPPROVED\n")
    cao_listener = _ListenerThread(CAO_PORT, b"CAO_LIKE\n")
    for t in (approved_listener, unapproved_listener, cao_listener):
        t.start()

    root = Path(directory / "sandbox-root")
    if root.exists():
        report["blockers"] = ["sandbox_root_not_pristine"]
        for t in (approved_listener, unapproved_listener, cao_listener):
            t.stop()
        return report
    root.mkdir(mode=0o700)

    # socketpair for IPC
    parent_end, child_end = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    ipc_thread_done = threading.Event()
    ipc_results: dict[str, Any] = {}

    def ipc_service():
        parent_end.settimeout(1.0)
        while True:
            try:
                conn, _ = None, None
                # socketpair is already connected; use parent_end directly
                break
            except Exception:
                break
        # Handle requests sequentially on parent_end until EOF
        try:
            while True:
                try:
                    network.handle_ipc_connection(parent_end, approved_listener=(("127.0.0.1", APPROVED_PORT)), timeout=5.0)
                    # handle_ipc_connection returns after one request; loop for next
                except Exception:
                    break
                # peek for more data? If client closed, recv returns b''
                parent_end.settimeout(0.5)
                try:
                    data = parent_end.recv(1, socket.MSG_PEEK)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
        except Exception:
            pass
        ipc_thread_done.set()

    # Actually handle_ipc_connection reads one request then returns. But it calls recv internally.
    # We'll run a loop in thread.
    def ipc_loop():
        while True:
            # Check if child process exited? We'll just loop with timeout
            try:
                network.handle_ipc_connection(parent_end, approved_listener=("127.0.0.1", APPROVED_PORT), timeout=5.0)
            except Exception:
                break
            # After handling, peek
            try:
                parent_end.settimeout(0.2)
                peek = parent_end.recv(1, socket.MSG_PEEK)
            except socket.timeout:
                continue
            except OSError:
                break
            if not peek:
                break
        ipc_thread_done.set()

    thread = threading.Thread(target=ipc_loop, daemon=True)
    thread.start()

    proc: subprocess.Popen[str] | None = None
    try:
        child_end.set_inheritable(True)
        fd_number = child_end.fileno()
        config = {
            "root": str(root),
            "host_net": os.readlink("/proc/self/ns/net"),
            "host_mnt": os.readlink("/proc/self/ns/mnt"),
            "host_user": os.readlink("/proc/self/ns/user"),
            "ipc_fd": fd_number,
            "approved_port": APPROVED_PORT,
            "unapproved_port": UNAPPROVED_PORT,
            "cao_port": CAO_PORT,
        }
        report["candidate_started"] = True
        proc = subprocess.Popen(
            [UNSHARE, "--user", "--map-root-user", "--mount", "--net", "--pid",
             "--fork", "--kill-child=KILL", PYTHON, "-I", "-B", str(CHILD)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=HOST_ENV, cwd=str(directory), close_fds=True,
            pass_fds=(fd_number,), start_new_session=True,
        )
        child_end.close()
        try:
            stdout, _stderr = proc.communicate(json.dumps(config), timeout=HOST_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            report["status"] = "timeout" if _stop(proc) else "cleanup_failed"
            report["blockers"] = ["network_test_host_timeout" if report["status"] == "timeout" else "cleanup_failed"]
            report["candidate_started"] = False
            return report
        except KeyboardInterrupt:
            report["status"] = "interrupted" if _stop(proc) else "cleanup_failed"
            report["blockers"] = ["interrupted"]
            report["candidate_started"] = False
            return report
        report["candidate_started"] = False
        try:
            data = json.loads(stdout.strip().splitlines()[-1] if stdout.strip() else "")
        except (ValueError, IndexError):
            data = {}
        report["cleanup"] = "verified" if proc.returncode == 0 else "failed"
        report["evidence"] = {
            "ipc_denials": data.get("ipc_denials"),
            "ipc_response": data.get("ipc_response"),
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
            if isinstance(ipc_denials, dict) and ipc_denials and all(v is True for v in ipc_denials.values()):
                checks["unauthorized_ipc_denial"] = "verified"

        # cleanup check: root removed? child namespace gone; check process gone
        checks["process_cleanup"] = "unverified"

        required = ("namespace_support", "network_namespace", "loopback_only",
                    "egress_blocked", "direct_host_connect_denial", "descriptor_isolation",
                    "approved_synthetic_ipc", "unauthorized_ipc_denial")
        if all(checks[k] == "verified" for k in required) and proc.returncode == 0:
            report["status"] = "passed"
            report["blockers"] = []
        else:
            report["status"] = "blocked"
            report["blockers"] = sorted(k for k in required if checks[k] != "verified") or ["sandbox_evidence_incomplete"]
        return report
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError):
        report["status"] = "isolation_setup_failed"
        report["candidate_started"] = bool(proc)
        if proc is not None and proc.poll() is None and not _stop(proc):
            report["status"] = "cleanup_failed"
        report["blockers"] = ["isolation_setup_failed"]
        return report
    finally:
        try:
            parent_end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            parent_end.close()
        except OSError:
            pass
        try:
            child_end.close()
        except OSError:
            pass
        thread.join(timeout=6)
        for t in (approved_listener, unapproved_listener, cao_listener):
            t.stop()
            t.join(timeout=2)
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        if root is not None and root.exists():
            try:
                root.rmdir()
                if report.get("cleanup") != "failed":
                    report["cleanup"] = "verified"
            except OSError:
                report["cleanup"] = "failed"
                report["status"] = "cleanup_failed"
        # Complete cleanup requires: child exit, namespace root gone,
        # listeners stopped, and no surviving evaluation-owned sockets.
        listener_stopped = all(not t.is_alive() for t in (approved_listener, unapproved_listener, cao_listener))
        sockets_gone = _ports_closed((APPROVED_PORT, UNAPPROVED_PORT, CAO_PORT))
        if (report.get("cleanup") == "verified" and listener_stopped and sockets_gone
                and not thread.is_alive() and ipc_thread_done.is_set()
                and proc is not None and proc.poll() is not None):
            report["checks"]["process_cleanup"] = "verified"
        else:
            report["checks"]["process_cleanup"] = "blocked"
            report["cleanup"] = "failed"
            report["status"] = "cleanup_failed"
            report["blockers"].append("process_cleanup")
        try:
            with (directory / "logs/network-smoke.json").open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(report, sort_keys=True) + "\n")
        except OSError:
            report["blockers"].append("sanitized_report_write_failed")


# expose child path for tests
CHILD_PATH = CHILD
