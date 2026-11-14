"""Verify the synthetic pilot evidence and copy an exact review snapshot."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Any

from ..controller import evaluate, mock_approval
from ..pilot import harness
from .policy import policy_digest

DIFF_SHA256 = "cc6e5b19589d2f69f7e0c5a230b43542f82c90e56d95be30fa7171e25c069bac"
FILES = dict(harness.BASE_FILES)
FILES.update(harness.PATCH_FILES)


def hashes() -> dict[str, str]:
    return {name: hashlib.sha256(data.encode()).hexdigest() for name, data in sorted(FILES.items())}


def verify_pilot(name: str) -> dict[str, Any]:
    _, repo = harness._paths(name)
    manifest = harness.read_manifest(name)
    rules = harness.policy()
    approved = mock_approval(manifest, rules, manifest.get("target_base_revision", ""))
    result = harness.read_report(name)
    if (evaluate(manifest, rules, approved)["decision"] != "accepted_dry_run"
            or manifest["role"] != "worker" or manifest["target_repository"] != str(repo)
            or manifest["task_id"] != "synthetic-pilot" or manifest["approved_plan_ref"] != "synthetic-plan"
            or manifest["target_base_revision"] != harness.BASE_REVISION
            or manifest["allowed_file_scope"] != ["normalizer.py", "test_normalizer.py"]
            or manifest["required_checks"] != ["unit-tests"] or manifest["retry_limit"] != 0
            or result["status"] != "passed" or result["quality_gate"] != "passed"
            or result["base_revision"] != harness.BASE_REVISION or result["diff_sha256"] != DIFF_SHA256
            or not harness._exact_files(repo, FILES, git=True)
            or harness._git(repo, "rev-parse", "HEAD").strip() != harness.BASE_REVISION):
        raise ValueError("invalid synthetic evidence")
    diff = harness._git(repo, "diff", "--no-ext-diff", "--no-textconv", "--binary")
    if hashlib.sha256(diff.encode()).hexdigest() != DIFF_SHA256:
        raise ValueError("diff mismatch")
    return {
        "task_id": "synthetic-pilot", "acceptance_ref": "synthetic-plan",
        "base_revision": harness.BASE_REVISION, "diff_sha256": DIFF_SHA256,
        "files": hashes(), "quality_gate": "synthetic-unit-tests-passed",
        "reviewer_policy_sha256": policy_digest(),
    }


def prepare_snapshot(name: str, dest: Path, evidence: dict[str, Any]) -> None:
    """Copy only pinned regular files, checking opened descriptors and content."""
    _, repo = harness._paths(name)
    if evidence != verify_pilot(name) or dest.exists() or dest.is_symlink():
        raise ValueError("invalid snapshot inputs")
    dest.mkdir(mode=0o700)
    for filename, expected in sorted(evidence["files"].items()):
        fd = os.open(repo / filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > 65536:
                raise ValueError("unsafe source")
            content = source.read(65537)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError("source mismatch")
        with (dest / filename).open("xb") as target:
            target.write(content)
        (dest / filename).chmod(0o400)
    dest.chmod(0o500)
    if not verify_snapshot(dest, evidence):
        raise ValueError("snapshot mismatch")


def verify_snapshot(dest: Path, evidence: dict[str, Any]) -> bool:
    if dest.is_symlink() or not dest.is_dir() or {p.name for p in dest.iterdir()} != set(FILES):
        return False
    if evidence.get("files") != hashes() or evidence.get("diff_sha256") != DIFF_SHA256:
        return False
    for name, expected in evidence["files"].items():
        path = dest / name
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
                or hashlib.sha256(path.read_bytes()).hexdigest() != expected):
            return False
    return True
