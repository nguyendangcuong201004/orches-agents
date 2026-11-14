"""Offline approval ledger prototype; not an identity or live-launch boundary.

The caller must protect the database and separate issuer and consumer authority.
No production operator authentication or launch integration is supplied here.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from .worker_runtime import WORKER_MODEL, WORKER_PROVIDER, WORKER_VARIANT


@dataclass(frozen=True)
class Approval:
    authorization_id: str
    operator_identity: str
    task_id: str
    manifest_digest: str
    workspace_revision: str
    runtime_policy_digest: str
    executable_config_digest: str
    provider: str
    model: str
    variant: str
    duration_seconds: int
    request_budget: int
    expires_at: int

    def valid(self) -> bool:
        strings = (self.authorization_id, self.operator_identity, self.task_id,
                   self.manifest_digest, self.workspace_revision, self.runtime_policy_digest,
                   self.executable_config_digest, self.provider, self.model, self.variant)
        return (all(isinstance(s, str) and bool(s) for s in strings)
                and self.provider == WORKER_PROVIDER and self.model == WORKER_MODEL
                and self.variant == WORKER_VARIANT
                and all(type(v) is int and v > 0 for v in
                        (self.duration_seconds, self.request_budget, self.expires_at)))


def initialize(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS approvals "
                   "(id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                   "state TEXT NOT NULL CHECK(state IN ('issued','consumed','revoked')))")


class OfflineIssuer:
    """Issuance requires a trusted caller; this class authenticates nobody."""

    def __init__(self, path: Path):
        self.path = path

    def issue(self, approval: Approval) -> bool:
        if not approval.valid():
            return False
        try:
            with sqlite3.connect(self.path) as db:
                db.execute("INSERT INTO approvals VALUES (?, ?, 'issued')",
                           (approval.authorization_id, json.dumps(asdict(approval), sort_keys=True)))
            return True
        except sqlite3.Error:
            return False

    def revoke(self, authorization_id: str) -> bool:
        try:
            with sqlite3.connect(self.path) as db:
                result = db.execute("UPDATE approvals SET state='revoked' WHERE id=? AND state='issued'",
                                    (authorization_id,))
                return result.rowcount == 1
        except sqlite3.Error:
            return False


class OfflineConsumer:
    def __init__(self, path: Path):
        self.path = path

    def consume(self, expected: Approval, *, now: int) -> bool:
        if not expected.valid() or type(now) is not int or now >= expected.expires_at:
            return False
        try:
            with sqlite3.connect(self.path, timeout=5) as db:
                db.execute("BEGIN IMMEDIATE")
                result = db.execute(
                    "UPDATE approvals SET state='consumed' "
                    "WHERE id=? AND payload=? AND state='issued'",
                    (expected.authorization_id, json.dumps(asdict(expected), sort_keys=True)),
                )
                return result.rowcount == 1
        except sqlite3.Error:
            return False
