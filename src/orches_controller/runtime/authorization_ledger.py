"""Offline approval ledger prototype; not an identity or live-launch boundary.

The caller must protect the database and separate issuer and consumer authority.
No production operator authentication or launch integration is supplied here.
"""
from __future__ import annotations

import json
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from .worker_runtime import WORKER_MODEL, WORKER_PROVIDER, WORKER_VARIANT
from .approval_contract import (ApprovalRequest, OperatorAuthorization, ConsumptionRecord,
                                FixtureVerificationPolicy, verify_fixture)

SCHEMA = ("CREATE TABLE approvals "
          "(id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
          "state TEXT NOT NULL CHECK(state IN ('issued','consumed','revoked')))")


def _identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        raise ValueError("unsafe ledger file")
    return info.st_dev, info.st_ino


def _connect(path: Path, identity: tuple[int, int] | None) -> sqlite3.Connection:
    if _identity(path) != identity:
        raise ValueError("ledger replaced")
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True, timeout=5)
    try:
        if _identity(path) != identity:
            raise ValueError("ledger replaced")
        rows = db.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
        if rows != [("table", "approvals", SCHEMA)]:
            raise ValueError("ledger schema mismatch")
        return db
    except BaseException:
        db.close()
        raise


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
    """Create a new private fixture database; never overwrite an existing path."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(SCHEMA)


class OfflineIssuer:
    """Issuance requires a trusted caller; this class authenticates nobody."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.identity = _identity(path)
        except (OSError, ValueError):
            self.identity = None

    def issue(self, approval: Approval) -> bool:
        if not approval.valid():
            return False
        try:
            with closing(_connect(self.path, self.identity)) as db, db:
                db.execute("INSERT INTO approvals VALUES (?, ?, 'issued')",
                           (approval.authorization_id, json.dumps(asdict(approval), sort_keys=True)))
            return True
        except (sqlite3.Error, OSError, ValueError):
            return False

    def revoke(self, authorization_id: str) -> bool:
        try:
            with closing(_connect(self.path, self.identity)) as db, db:
                result = db.execute("UPDATE approvals SET state='revoked' WHERE id=? AND state='issued'",
                                    (authorization_id,))
                return result.rowcount == 1
        except (sqlite3.Error, OSError, ValueError):
            return False

    def issue_fixture(self, request: ApprovalRequest, authorization: OperatorAuthorization,
                      policy: FixtureVerificationPolicy, *, now: int) -> bool:
        """Store a synthetic signed fixture, never an authenticated operator approval."""
        if not isinstance(authorization, OperatorAuthorization):
            return False
        state = ConsumptionRecord(authorization.authorization_id, "issued")
        if not verify_fixture(request, authorization, policy, state, now=now)[0]:
            return False
        payload = json.dumps({"request": json.loads(request.canonical()), "authorization": asdict(authorization)},
                             sort_keys=True, separators=(",", ":"))
        try:
            with closing(_connect(self.path, self.identity)) as db, db:
                db.execute("INSERT INTO approvals VALUES (?, ?, 'issued')",
                           (authorization.authorization_id, payload))
            return True
        except (sqlite3.Error, OSError, ValueError):
            return False


class OfflineConsumer:
    def __init__(self, path: Path):
        self.path = path
        try:
            self.identity = _identity(path)
        except (OSError, ValueError):
            self.identity = None

    def consume(self, expected: Approval, *, now: int) -> bool:
        if not expected.valid() or type(now) is not int or now >= expected.expires_at:
            return False
        try:
            with closing(_connect(self.path, self.identity)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                result = db.execute(
                    "UPDATE approvals SET state='consumed' "
                    "WHERE id=? AND payload=? AND state='issued'",
                    (expected.authorization_id, json.dumps(asdict(expected), sort_keys=True)),
                )
                return result.rowcount == 1
        except (sqlite3.Error, OSError, ValueError):
            return False

    def consume_fixture(self, request: ApprovalRequest, authorization: OperatorAuthorization,
                        policy: FixtureVerificationPolicy, *, now: int) -> bool:
        try:
            payload = json.dumps({"request": json.loads(request.canonical()), "authorization": asdict(authorization)},
                                 sort_keys=True, separators=(",", ":"))
            with closing(_connect(self.path, self.identity)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT payload, state FROM approvals WHERE id=?",
                                 (authorization.authorization_id,)).fetchone()
                if row is None or row[0] != payload:
                    return False
                state = ConsumptionRecord(authorization.authorization_id, row[1])
                if not verify_fixture(request, authorization, policy, state, now=now)[0]:
                    return False
                updated = db.execute("UPDATE approvals SET state='consumed' WHERE id=? AND state='issued'",
                                     (authorization.authorization_id,))
                return updated.rowcount == 1
        except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError):
            return False
