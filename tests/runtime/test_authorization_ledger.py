"""Behavioral tests for the offline-only approval ledger."""
import concurrent.futures
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from orches_controller.runtime.authorization_ledger import Approval, OfflineConsumer, OfflineIssuer, initialize
from orches_controller.runtime.worker_runtime import WORKER_MODEL, WORKER_PROVIDER, WORKER_VARIANT


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "ledger.sqlite"
        initialize(self.path)
        self.issuer = OfflineIssuer(self.path)
        self.consumer = OfflineConsumer(self.path)
        self.approval = Approval("id", "fixture-operator", "task", "manifest", "revision",
                                 "policy", "executable-config", WORKER_PROVIDER, WORKER_MODEL,
                                 WORKER_VARIANT, 300, 1, 2000)

    def test_durable_replay(self):
        self.assertTrue(self.issuer.issue(self.approval))
        self.assertTrue(self.consumer.consume(self.approval, now=1000))
        self.assertFalse(OfflineConsumer(self.path).consume(self.approval, now=1000))

    def test_concurrent_one_winner(self):
        self.assertTrue(self.issuer.issue(self.approval))
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: OfflineConsumer(self.path).consume(self.approval, now=1000),
                                    range(8)))
        self.assertEqual(sum(results), 1)

    def test_expired_and_revoked(self):
        self.assertTrue(self.issuer.issue(self.approval))
        self.assertFalse(self.consumer.consume(self.approval, now=2000))
        self.assertTrue(self.issuer.revoke("id"))
        self.assertFalse(self.consumer.consume(self.approval, now=1000))

    def test_bindings_cannot_be_changed(self):
        self.assertTrue(self.issuer.issue(self.approval))
        for field, value in (("manifest_digest", "other"), ("runtime_policy_digest", "other"),
                             ("executable_config_digest", "other"), ("workspace_revision", "other"),
                             ("model", "paid"), ("variant", "other"), ("request_budget", 2)):
            with self.subTest(field=field):
                self.assertFalse(self.consumer.consume(replace(self.approval, **{field: value}), now=1000))
        self.assertTrue(self.consumer.consume(self.approval, now=1000))

    def test_database_error_fails_closed(self):
        missing = OfflineConsumer(self.path / "missing")
        self.assertFalse(missing.consume(self.approval, now=1000))


if __name__ == "__main__":
    unittest.main()
