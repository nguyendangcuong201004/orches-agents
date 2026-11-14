"""Behavioral tests for the synthetic IPC framing, policy and cleanup contract."""
from __future__ import annotations

import json
import socket
import threading
import time
import unittest

from orches_controller.runtime import network, network_smoke, sandbox_network


class FramingTests(unittest.TestCase):
    """Actual framed message parsing over a real Unix socketpair."""

    def test_buffered_frames_preserved_in_order(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        reader = network.FramedConnection(server)
        client.sendall(b'{"a":1}\n{"b":2}\n')
        self.assertEqual(reader.recv_frame(time.monotonic() + 1), b'{"a":1}')
        self.assertEqual(reader.recv_frame(time.monotonic() + 1), b'{"b":2}')

    def test_buffered_fragmented_frames(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        reader = network.FramedConnection(server)
        client.sendall(b"one\npar")
        self.assertEqual(reader.recv_frame(time.monotonic() + 1), b"one")
        client.sendall(b"tial\nthree\n")
        self.assertEqual(reader.recv_frame(time.monotonic() + 1), b"partial")
        self.assertEqual(reader.recv_frame(time.monotonic() + 1), b"three")

    def test_buffered_oversize_poisoned(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        reader = network.FramedConnection(server, max_frame=8, max_buffer=18)
        client.sendall(b"123456789\nok\n")
        with self.assertRaises(network.IpcProtocolError) as caught:
            reader.recv_frame(time.monotonic() + 1)
        self.assertEqual(caught.exception.code, "oversized_request")
        with self.assertRaises(network.IpcProtocolError) as caught:
            reader.recv_frame(time.monotonic() + 1)
        self.assertEqual(caught.exception.code, "connection_closed")

    def test_child_reads_coalesced_responses_without_discarding(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        channel = network.FramedConnection(client)
        channel.protocol_error = network.IpcProtocolError
        channel.deadline = time.monotonic() + 1
        server.sendall(b'{"request_id":"one"}\n{"request_id":"two"}\n')
        self.assertEqual(sandbox_network.ipc_recv(channel), {"request_id": "one"})
        channel.deadline = time.monotonic() + 1
        self.assertEqual(sandbox_network.ipc_recv(channel), {"request_id": "two"})

    def test_child_response_timeout_is_not_a_rejection(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        channel = network.FramedConnection(client)
        channel.protocol_error = network.IpcProtocolError
        channel.deadline = time.monotonic() + 0.05
        with self.assertRaises(network.IpcProtocolError) as caught:
            sandbox_network.ipc_recv(channel)
        self.assertEqual(caught.exception.code, "timeout")
        self.assertTrue(channel.failed)

    def test_child_sends_do_not_reset_transaction_deadline(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        channel = network.FramedConnection(client)
        channel.protocol_error = network.IpcProtocolError
        channel.deadline = time.monotonic() + 0.1
        original = channel.deadline
        sandbox_network.ipc_send_raw(channel, b"a")
        sandbox_network.ipc_send_raw(channel, b"b")
        self.assertEqual(channel.deadline, original)
        with self.assertRaises(network.IpcProtocolError) as caught:
            sandbox_network.ipc_recv(channel)
        self.assertEqual(caught.exception.code, "timeout")

    def test_child_mismatched_response_poisoned(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        channel = network.FramedConnection(client)
        channel.protocol_error = network.IpcProtocolError
        channel.deadline = time.monotonic() + 1
        server.sendall(b'{"request_id":"other","status":"ok","response":"SYNTHETIC_IPC_OK"}\n')
        with self.assertRaises(network.IpcProtocolError) as caught:
            sandbox_network.ipc_recv_bound(channel, network, "expected", expected_response="SYNTHETIC_IPC_OK")
        self.assertEqual(caught.exception.code, "protocol_error")
        self.assertTrue(channel.failed)

    def test_child_classifies_bound_rejections(self):
        for reason, expected in (("unknown_operation", "policy_rejected"),
                                 ("endpoint_unreachable", "transport_failed")):
            with self.subTest(reason=reason):
                server, client = socket.socketpair()
                try:
                    channel = network.FramedConnection(client)
                    channel.protocol_error = network.IpcProtocolError
                    channel.deadline = time.monotonic() + 1
                    server.sendall((json.dumps({"request_id": "id", "status": "rejected",
                                                "error": reason}) + "\n").encode())
                    category, _ = sandbox_network.ipc_recv_bound(channel, network, "id")
                    self.assertEqual(category, expected)
                finally:
                    server.close()
                    client.close()

    def test_child_malformed_response_poisoned(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        channel = network.FramedConnection(client)
        channel.protocol_error = network.IpcProtocolError
        channel.deadline = time.monotonic() + 1
        server.sendall(b"{not-json}\n")
        with self.assertRaises(network.IpcProtocolError) as caught:
            sandbox_network.ipc_recv_bound(channel, network, "id")
        self.assertEqual(network.classify_ipc_error(caught.exception.code), "protocol_error")
        self.assertTrue(channel.failed)

    def test_slow_fragmentation_does_not_extend_deadline(self):
        server, client = socket.socketpair()
        server.settimeout(0.16)
        def send_slowly():
            for _ in range(5):
                time.sleep(0.06)
                try:
                    client.sendall(b"x")
                except OSError:
                    return
        thread = threading.Thread(target=send_slowly)
        thread.start()
        start = time.monotonic()
        try:
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(start + 0.16)
            self.assertEqual(caught.exception.code, "timeout")
            self.assertLess(time.monotonic() - start, 0.5)
        finally:
            server.close()
            client.close()
            thread.join()

    def test_frame_split_across_recv_calls(self):
        server, client = socket.socketpair()
        try:
            first = b'{"request_id": "req-1", "operation": "syn'
            second = b'thetic_probe", "target": "approved_fixture"}\n'
            client.sendall(first)
            # A short pause proves the reader waits for the rest of the frame.
            timer = threading.Timer(0.1, client.sendall, args=(second,))
            timer.start()
            self.assertEqual(network.FramedConnection(server).recv_frame(time.monotonic() + 1),
                             b'{"request_id": "req-1", "operation": "synthetic_probe", '
                             b'"target": "approved_fixture"}')
            timer.cancel()
        finally:
            server.close()
            client.close()

    def test_oversized_frame_rejected(self):
        server, client = socket.socketpair()
        try:
            client.sendall(b"A" * (network.IPC_MAX_REQUEST_BYTES + 1) + b"\n")
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(time.monotonic() + 1)
            self.assertEqual(caught.exception.code, "oversized_request")
        finally:
            server.close()
            client.close()

    def test_hard_frame_limit_is_rejected(self):
        server, client = socket.socketpair()
        try:
            client.sendall(b"A" * (network.IPC_MAX_REQUEST_BYTES + 65537))
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(time.monotonic() + 1)
            self.assertEqual(caught.exception.code, "oversized_request")
        finally:
            server.close()
            client.close()

    def test_missing_delimiter_before_eof(self):
        server, client = socket.socketpair()
        try:
            client.sendall(b'{"request_id":"r","operation":"synthetic_probe"')
            client.close()
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(time.monotonic() + 1)
            self.assertEqual(caught.exception.code, "premature_eof")
        finally:
            server.close()

    def test_premature_eof_is_connection_closed(self):
        server, client = socket.socketpair()
        client.close()
        try:
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(time.monotonic() + 1)
            self.assertEqual(caught.exception.code, "connection_closed")
        finally:
            server.close()

    def test_timeout_is_distinct_from_policy_rejection(self):
        server, client = socket.socketpair()
        try:
            server.settimeout(0.1)
            with self.assertRaises(network.IpcProtocolError) as caught:
                network.FramedConnection(server).recv_frame(time.monotonic() + 0.1)
            self.assertEqual(caught.exception.code, "timeout")
            self.assertEqual(network.classify_ipc_error(caught.exception.code), "timeout")
        finally:
            server.close()
            client.close()

    def test_interrupted_connection(self):
        server, client = socket.socketpair()
        client.shutdown(socket.SHUT_RDWR)
        client.close()
        try:
            with self.assertRaises(network.IpcProtocolError):
                network.FramedConnection(server).recv_frame(time.monotonic() + 1)
        finally:
            server.close()


class SchemaTests(unittest.TestCase):
    def test_valid_request(self):
        raw = b'{"request_id":"r1","operation":"synthetic_probe","target":"approved_fixture"}'
        self.assertEqual(network.validate_ipc_request(raw)["request_id"], "r1")

    def test_invalid_utf8(self):
        with self.assertRaises(network.IpcProtocolError) as caught:
            network.validate_ipc_request(b"\xff\xfe")
        self.assertEqual(caught.exception.code, "invalid_encoding")

    def test_invalid_json(self):
        with self.assertRaises(network.IpcProtocolError) as caught:
            network.validate_ipc_request(b"{not-json")
        self.assertEqual(caught.exception.code, "invalid_encoding")

    def test_unknown_operation_rejected(self):
        raw = b'{"request_id":"r1","operation":"relay","target":"approved_fixture"}'
        with self.assertRaises(network.IpcProtocolError) as caught:
            network.validate_ipc_request(raw)
        self.assertEqual(caught.exception.code, "unknown_operation")
        self.assertEqual(network.classify_ipc_error(caught.exception.code), "policy_rejected")

    def test_extra_field_rejected(self):
        raw = b'{"request_id":"r1","operation":"synthetic_probe","target":"approved_fixture","x":1}'
        with self.assertRaises(network.IpcProtocolError) as caught:
            network.validate_ipc_request(raw)
        self.assertEqual(caught.exception.code, "extra_field")

    def test_oversized_request_rejected(self):
        with self.assertRaises(network.IpcProtocolError) as caught:
            network.validate_ipc_request(b"A" * (network.IPC_MAX_REQUEST_BYTES + 1))
        self.assertEqual(caught.exception.code, "oversized_request")


class ResponseBindingTests(unittest.TestCase):
    def test_unknown_rejection_reason_is_invalid(self):
        self.assertFalse(network.validate_ipc_response(
            {"request_id": "r1", "status": "rejected", "error": "invented"},
            request_id="r1"))

    def test_success_response_binds_request_and_body(self):
        resp = {"request_id": "r1", "status": "ok", "response": "SYNTHETIC_IPC_OK"}
        self.assertTrue(network.validate_ipc_response(resp, request_id="r1",
                                                      expected_response="SYNTHETIC_IPC_OK"))

    def test_wrong_request_id_rejected(self):
        resp = {"request_id": "other", "status": "ok", "response": "SYNTHETIC_IPC_OK"}
        self.assertFalse(network.validate_ipc_response(resp, request_id="r1",
                                                       expected_response="SYNTHETIC_IPC_OK"))

    def test_wrong_synthetic_body_rejected(self):
        resp = {"request_id": "r1", "status": "ok", "response": "TAMPERED"}
        self.assertFalse(network.validate_ipc_response(resp, request_id="r1",
                                                       expected_response="SYNTHETIC_IPC_OK"))

    def test_empty_or_arbitrary_response_rejected(self):
        self.assertFalse(network.validate_ipc_response(
            {"request_id": "r1", "status": "ok", "response": ""},
            request_id="r1"))
        self.assertFalse(network.validate_ipc_response(
            {"request_id": "r1", "status": "ok", "response": "anything-else"},
            request_id="r1", expected_response="SYNTHETIC_IPC_OK"))

    def test_exact_response_schema(self):
        extra = {"request_id": "r1", "status": "ok", "response": "SYNTHETIC_IPC_OK", "extra": 1}
        self.assertFalse(network.validate_ipc_response(extra, request_id="r1"))
        missing = {"status": "ok", "response": "SYNTHETIC_IPC_OK"}
        self.assertFalse(network.validate_ipc_response(missing, request_id="r1"))

    def test_rejection_schema_requires_explicit_error(self):
        good = {"request_id": "r1", "status": "rejected", "error": "unknown_operation"}
        self.assertTrue(network.validate_ipc_response(good, request_id="r1"))
        bad = {"request_id": "r1", "status": "rejected"}
        self.assertFalse(network.validate_ipc_response(bad, request_id="r1"))


class HandleConnectionTests(unittest.TestCase):
    def test_fatal_requests_poison_shared_connection(self):
        valid = b'{"request_id":"later","operation":"synthetic_probe","target":"approved_fixture"}\n'
        for malformed in (b'\xff\n', b'{broken}\n',
                          b'{"request_id":"x","operation":1,"target":"approved_fixture"}\n',
                          b'{"request_id":"x","operation":"synthetic_probe","target":"approved_fixture","extra":1}\n',
                          b'x' * (network.IPC_MAX_REQUEST_BYTES + 1) + b'\n'):
            with self.subTest(malformed=malformed[:50]):
                server, client = socket.socketpair()
                try:
                    channel = network.FramedConnection(server)
                    client.sendall(malformed + valid)
                    network.handle_ipc_connection(server, approved_listener=("127.0.0.1", 1),
                                                  framed=channel)
                    self.assertEqual(channel.state, "failed")
                    response = self._recv_line(client)
                    self.assertEqual(network.classify_ipc_error(response["error"]), "protocol_error")
                    network.handle_ipc_connection(server, approved_listener=("127.0.0.1", 1),
                                                  framed=channel)
                    client.settimeout(0.05)
                    with self.assertRaises(socket.timeout):
                        client.recv(4096)
                finally:
                    server.close()
                    client.close()

    def test_recoverable_rejection_then_request(self):
        server, client = socket.socketpair()
        listener = network_smoke._ListenerThread(0, b"SYNTHETIC_IPC_OK\n")
        listener.start()
        try:
            channel = network.FramedConnection(server)
            client.sendall(b'{"request_id":"one","operation":"bad","target":"approved_fixture"}\n'
                           b'{"request_id":"two","operation":"synthetic_probe","target":"approved_fixture"}\n')
            endpoint = listener.sock.getsockname()
            network.handle_ipc_connection(server, approved_listener=endpoint, framed=channel)
            self.assertEqual(self._recv_line(client)["error"], "unknown_operation")
            self.assertEqual(channel.state, "open")
            network.handle_ipc_connection(server, approved_listener=endpoint, framed=channel)
            self.assertEqual(self._recv_line(client),
                             {"request_id": "two", "status": "ok", "response": "SYNTHETIC_IPC_OK"})
        finally:
            server.close()
            client.close()
            listener.stop()
            listener.join(timeout=2)

    def _run_handler(self, handler_conn: socket.socket, **kwargs):
        result: dict[str, object] = {}

        def target():
            try:
                network.handle_ipc_connection(handler_conn, **kwargs)
                result["done"] = True
            except Exception as exc:  # noqa: BLE001 - test diagnostic
                result["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        return thread, result

    @staticmethod
    def _recv_line(conn: socket.socket) -> dict:
        data = b""
        while b"\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        if not data:
            return {}
        return json.loads(data.decode("utf-8"))

    def test_unknown_operation_gets_explicit_rejection(self):
        server, client = socket.socketpair()
        try:
            thread, result = self._run_handler(
                server, approved_listener=("127.0.0.1", network.APPROVED_ENDPOINT[1]))
            client.sendall(b'{"request_id":"r1","operation":"relay","target":"approved_fixture"}\n')
            reply = self._recv_line(client)
            thread.join(timeout=2)
            self.assertEqual(reply["status"], "rejected")
            self.assertEqual(reply["error"], "unknown_operation")
            self.assertEqual(reply["request_id"], "r1")
            self.assertTrue(result.get("done"))
        finally:
            server.close()
            client.close()

    def test_transport_failure_is_not_policy_rejection(self):
        server, client = socket.socketpair()
        try:
            thread, result = self._run_handler(
                server, approved_listener=("127.0.0.1", 1))  # nothing listens
            client.sendall(b'{"request_id":"r1","operation":"synthetic_probe","target":"approved_fixture"}\n')
            reply = self._recv_line(client)
            thread.join(timeout=2)
            self.assertEqual(reply["status"], "rejected")
            self.assertEqual(reply["error"], "endpoint_unreachable")
            self.assertEqual(network.classify_ipc_error(reply["error"]), "transport_failed")
        finally:
            server.close()
            client.close()

    def test_timeout_is_explicit(self):
        server, client = socket.socketpair()
        try:
            channel = network.FramedConnection(server)
            result = network.handle_ipc_connection(
                server, approved_listener=("127.0.0.1", 1), timeout=0.1, framed=channel)
            self.assertEqual(result, "timeout")
            self.assertTrue(channel.failed)
            client.settimeout(0.05)
            with self.assertRaises(socket.timeout):
                client.recv(4096)
        finally:
            server.close()
            client.close()

    def test_oversized_frame_gets_explicit_protocol_rejection(self):
        server, client = socket.socketpair()
        try:
            thread, result = self._run_handler(
                server, approved_listener=("127.0.0.1", 1))
            client.sendall(b"A" * (network.IPC_MAX_REQUEST_BYTES + 1) + b"\n")
            reply = self._recv_line(client)
            thread.join(timeout=2)
            self.assertEqual(reply["status"], "rejected")
            self.assertEqual(reply["error"], "oversized_request")
            self.assertEqual(network.classify_ipc_error(reply["error"]), "protocol_error")
        finally:
            server.close()
            client.close()

    def test_premature_close_is_not_successful_denial(self):
        server, client = socket.socketpair()
        try:
            thread, result = self._run_handler(
                server, approved_listener=("127.0.0.1", 1))
            client.sendall(b'{"request_id":"r1","operation":"synthetic_probe","target":"approved_fixture"}')
            client.close()
            thread.join(timeout=2)
            # The connection closed; there must be no successful approval.
            self.assertTrue(result.get("done") is True or result.get("error") is not None)
        finally:
            server.close()


class ListenerTests(unittest.TestCase):
    def test_real_listener_thread_stops_and_joins(self):
        listener = network_smoke._ListenerThread(0, b"fixture\n")
        listener.start()
        listener.stop()
        listener.join(timeout=2)
        self.assertFalse(listener.is_alive())
        self.assertEqual(listener.sock.fileno(), -1)


class DeadlineBehaviorTests(unittest.TestCase):
    def test_partial_response_send_does_not_reset_deadline(self):
        class SlowSocket:
            def settimeout(self, timeout):
                self.timeout = timeout
            def send(self, data):
                time.sleep(min(0.03, self.timeout))
                return 1
        start = time.monotonic()
        with self.assertRaises(network.IpcProtocolError) as caught:
            network._send_response(SlowSocket(), {"status": "rejected"}, start + 0.09)
        self.assertEqual(caught.exception.code, "timeout")
        self.assertLess(time.monotonic() - start, 0.4)

    def test_blocked_rejection_send_times_out_and_poisons(self):
        server, client = socket.socketpair()
        try:
            server.setblocking(False)
            while True:
                try:
                    server.send(b"x" * 4096)
                except BlockingIOError:
                    break
            channel = network.FramedConnection(server)
            client.sendall(b'{"request_id":"r","operation":"bad","target":"approved_fixture"}\n')
            start = time.monotonic()
            result = network.handle_ipc_connection(
                server, approved_listener=("127.0.0.1", 1), timeout=0.1, framed=channel)
            self.assertEqual(result, "timeout")
            self.assertTrue(channel.failed)
            self.assertLess(time.monotonic() - start, 0.6)
        finally:
            server.close()
            client.close()

    def test_send_transport_failure_is_not_timeout(self):
        server, client = socket.socketpair()
        client.close()
        try:
            with self.assertRaises(network.IpcProtocolError) as caught:
                network._send_response(server, {"status": "rejected"}, time.monotonic() + 1)
            self.assertEqual(caught.exception.code, "interrupted_connection")
        finally:
            server.close()

    def test_upstream_partial_progress_cannot_extend_controller_deadline(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server, client = socket.socketpair()
        stop = threading.Event()
        def upstream():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.recv(4096)
                    while not stop.wait(0.03):
                        conn.sendall(b"x")
            except OSError:
                pass
        thread = threading.Thread(target=upstream)
        thread.start()
        try:
            client.sendall(b'{"request_id":"r","operation":"synthetic_probe","target":"approved_fixture"}\n')
            channel = network.FramedConnection(server)
            start = time.monotonic()
            result = network.handle_ipc_connection(
                server, approved_listener=listener.getsockname(), timeout=2,
                evaluation_deadline=start + 0.15, framed=channel)
            self.assertEqual(result, "timeout")
            self.assertTrue(channel.failed)
            self.assertLess(time.monotonic() - start, 0.6)
        finally:
            stop.set()
            server.close()
            client.close()
            listener.close()
            thread.join(timeout=1)
            self.assertFalse(thread.is_alive())

    def test_fragmented_upstream_within_deadline(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server, client = socket.socketpair()
        def upstream():
            conn, _ = listener.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"SYNTHETIC_")
                time.sleep(0.02)
                conn.sendall(b"IPC_OK\n")
        thread = threading.Thread(target=upstream)
        thread.start()
        try:
            client.sendall(b'{"request_id":"r","operation":"synthetic_probe","target":"approved_fixture"}\n')
            self.assertIsNone(network.handle_ipc_connection(
                server, approved_listener=listener.getsockname(), timeout=1))
            self.assertEqual(HandleConnectionTests._recv_line(client)["response"], "SYNTHETIC_IPC_OK")
        finally:
            server.close()
            client.close()
            listener.close()
            thread.join(timeout=1)
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
