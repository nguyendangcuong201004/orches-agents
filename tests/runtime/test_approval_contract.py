"""Offline-only authorization behavior using synthetic keys and SQLite."""
import concurrent.futures
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from orches_controller.runtime.approval_contract import (
    ApprovalRequest, ConsumptionRecord, FixtureVerificationPolicy, OperatorAuthorization,
    dry_run, request_digest, verify_fixture,
)
from orches_controller.runtime.authorization_ledger import OfflineConsumer, OfflineIssuer, initialize
from orches_controller.runtime.worker_runtime import WORKER_MODEL, WORKER_PROVIDER, WORKER_VARIANT


class ApprovalContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.sqlite"
        initialize(self.path)
        self.request = ApprovalRequest("req-1", "task-1", "a" * 64, "/synthetic/workspace",
                                       "b" * 40, "c" * 64, "d" * 64, "/synthetic/executable",
                                       "e" * 64, "f" * 64, WORKER_PROVIDER, WORKER_MODEL,
                                       WORKER_VARIANT, ("edit", "write"), 300, 1, "none", "none", 2000)
        self.policy = FixtureVerificationPolicy("synthetic-operator", b"synthetic-test-key")
        unsigned = OperatorAuthorization("auth-1", "synthetic-operator", request_digest(self.request), "")
        self.auth = replace(unsigned, signature=hmac.new(self.policy.key, unsigned.payload(),
                                                         hashlib.sha256).hexdigest())
        self.state = ConsumptionRecord("auth-1", "issued")
        self.issuer = OfflineIssuer(self.path)
        self.consumer = OfflineConsumer(self.path)

    def verify(self, request=None, auth=None, policy=None, state=None, now=1000):
        return verify_fixture(request or self.request, auth or self.auth, policy or self.policy,
                              state or self.state, now=now)[0]

    def test_canonical_json_and_strict_fields(self):
        canonical = self.request.canonical()
        self.assertEqual(ApprovalRequest.from_json(canonical), self.request)
        reordered = json.dumps(dict(reversed(list(asdict(self.request).items()))))
        self.assertEqual(ApprovalRequest.from_json(reordered).canonical(), canonical)
        for text in (canonical[:-1] + ',"task_id":"other"}',
                     canonical[:-1] + ',"unknown":true}',
                     canonical.replace('"request_budget":1', '"request_budget":true')):
            with self.subTest(text=text), self.assertRaises(ValueError):
                ApprovalRequest.from_json(text)

    def test_all_bindings_and_policy_substitutions_rejected(self):
        mutations = {
            "request_id": "another", "task_id": "another", "manifest_digest": "0" * 64,
            "workspace_identity": "/different", "workspace_revision": "0" * 40,
            "runtime_policy_digest": "0" * 64, "runtime_contract_digest": "0" * 64,
            "executable_identity": "/different", "executable_digest": "0" * 64,
            "managed_config_digest": "0" * 64, "provider": "other", "model": "paid",
            "variant": "other", "tool_permissions": ("edit",), "duration_seconds": 301,
            "request_budget": 2, "retry_policy": "retry", "fallback_policy": "paid",
            "expires_at": 2001,
        }
        self.assertTrue(self.verify())
        for field, value in mutations.items():
            with self.subTest(field=field):
                self.assertFalse(self.verify(request=replace(self.request, **{field: value})))

    def test_signature_identity_time_and_state(self):
        self.assertFalse(verify_fixture(self.request, None, self.policy, self.state, now=1000)[0])
        self.assertFalse(self.verify(auth=replace(self.auth, signature="0" * 64)))
        self.assertFalse(self.verify(policy=FixtureVerificationPolicy("other", b"synthetic-test-key")))
        self.assertFalse(self.verify(now=2000))
        for status in ("revoked", "consumed", "missing"):
            self.assertFalse(self.verify(state=ConsumptionRecord("auth-1", status)))

    def test_one_use_concurrent_and_persistent(self):
        self.assertTrue(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        self.assertFalse(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(lambda _: OfflineConsumer(self.path).consume_fixture(
                self.request, self.auth, self.policy, now=1000), range(8)))
        self.assertEqual(sum(outcomes), 1)
        self.assertFalse(OfflineConsumer(self.path).consume_fixture(self.request, self.auth, self.policy, now=1000))

    def test_restoring_old_snapshot_allows_fixture_replay(self):
        """Document an unresolved threat; this is not an anti-rollback test pass."""
        self.assertTrue(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        snapshot = self.path.parent / "old-snapshot.sqlite"
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(snapshot)) as backup:
            source.backup(backup)
        self.assertTrue(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))
        with closing(sqlite3.connect(snapshot)) as backup, closing(sqlite3.connect(self.path)) as target:
            backup.backup(target)
        # SQLite backup restores bytes without replacing the inode. No protected
        # external state exists, so the same consumer can accept the replay.
        self.assertTrue(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))

    def test_claimed_operator_and_request_digest_cannot_be_changed(self):
        for authorization in (replace(self.auth, operator_identity="forged"),
                              replace(self.auth, request_digest="0" * 64)):
            self.assertFalse(verify_fixture(self.request, authorization, self.policy,
                                            self.state, now=1000)[0])

    def test_revocation_and_expiration(self):
        self.assertTrue(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        self.assertFalse(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=2000))
        self.assertTrue(self.issuer.revoke("auth-1"))
        self.assertFalse(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))

    def test_transaction_error_and_corrupt_database_fail_closed(self):
        self.assertTrue(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        with patch("orches_controller.runtime.authorization_ledger.verify_fixture",
                   side_effect=sqlite3.OperationalError("synthetic failure")):
            self.assertFalse(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))
        self.assertTrue(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))
        with self.path.open("wb") as stream:
            stream.write(b"not a sqlite database")
        self.assertFalse(self.consumer.consume_fixture(self.request, self.auth, self.policy, now=1000))

    def test_symlink_and_replacement_rejected(self):
        link = self.path.parent / "link"
        link.symlink_to(self.path)
        self.assertFalse(OfflineIssuer(link).issue_fixture(self.request, self.auth, self.policy, now=1000))
        moved = self.path.parent / "original"
        os.rename(self.path, moved)
        initialize(self.path)
        self.assertFalse(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))

    def test_schema_and_permissions_fail_closed(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE unexpected (value TEXT)")
        self.assertFalse(self.issuer.issue_fixture(self.request, self.auth, self.policy, now=1000))
        os.chmod(self.path, 0o666)
        self.assertFalse(OfflineConsumer(self.path).consume_fixture(
            self.request, self.auth, self.policy, now=1000))

    def test_dry_run_is_not_live_authorization(self):
        with patch("subprocess.Popen", side_effect=AssertionError("must not execute")):
            result = dry_run(self.request, self.auth, self.policy, self.state, now=1000)
        self.assertTrue(result["fixture_valid"])
        self.assertEqual(result["operator_authentication"], "unverified")
        self.assertEqual(result["ledger_state_authenticity"], "unverified")
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)
        self.assertTrue(dry_run(self.request, self.auth, self.policy,
                                ConsumptionRecord("auth-1", "consumed"), now=1000)["replay_would_be_rejected"])


if __name__ == "__main__":
    unittest.main()
