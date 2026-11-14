"""Disposable, fixed-fixture pilot; not a security sandbox or a live runner."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..controller import digest, evaluate, load_json, mock_approval
from ..preflight import NATIVE_WORKER, PROJECT, _candidate_identity, _inspect

ROOT = PROJECT / "tmp" / "local-pilot"
BASE_FILES = {
    "README.md": "# Synthetic pilot\n\nImplement normalize and add tests.\n",
    "normalizer.py": '"""Synthetic string normalization exercise."""\n\n',
    "test_normalizer.py": (
        '"""Baseline synthetic test."""\n'
        "import unittest\n\n"
        "class BaselineTest(unittest.TestCase):\n"
        "    def test_baseline(self):\n"
        "        self.assertTrue(True)\n"
    ),
}
PATCH_FILES = {
    "normalizer.py": (
        '"""Synthetic string normalization exercise."""\n\n'
        "def normalize(value):\n"
        '    return " ".join(value.split()).lower()\n'
    ),
    "test_normalizer.py": (
        '"""Synthetic normalization tests."""\n'
        "import unittest\n"
        "from normalizer import normalize\n\n"
        "class NormalizerTest(unittest.TestCase):\n"
        "    def test_normalize(self):\n"
        '        self.assertEqual(normalize("  Hello  WORLD "), "hello world")\n'
        '        self.assertEqual(normalize("  "), "")\n'
    ),
}
REVIEWER_FILES = {
    "config.toml": "",
    "orches_reviewer.config.toml": (
        'sandbox_mode = "read-only"\napproval_policy = "never"\nweb_search = "disabled"\n'
    ),
}
ENV = {
    "HOME": "/dev/null", "XDG_CONFIG_HOME": "/dev/null", "XDG_DATA_HOME": "/dev/null",
    "XDG_CACHE_HOME": "/dev/null", "PATH": "/usr/bin:/bin",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
    "GIT_AUTHOR_NAME": "Synthetic Pilot", "GIT_AUTHOR_EMAIL": "pilot@example.invalid",
    "GIT_COMMITTER_NAME": "Synthetic Pilot", "GIT_COMMITTER_EMAIL": "pilot@example.invalid",
    "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+0000",
    "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+0000",
}
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
BASE_REVISION = "5af32f814f2ee46b35bb2ab7e2c9023bf1821fa6"


class PilotError(Exception):
    """Fixed error codes only; never display untrusted inputs."""


def _paths(name: str) -> tuple[Path, Path]:
    if not NAME.fullmatch(name):
        raise PilotError("invalid_pilot_name")
    # Refuse symlinked ancestors rather than accepting a redirected workspace.
    for path in (PROJECT / "tmp", ROOT, ROOT / name):
        if path.is_symlink() or (path.exists() and path.resolve() != path):
            raise PilotError("unsafe_pilot_path")
    return ROOT / name, ROOT / name / "repo"


def _git(repo: Path, *args: str) -> str:
    cmd = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "commit.gpgsign=false", "-C", str(repo), *args]
    result = subprocess.run(cmd, env=ENV, capture_output=True, text=True, timeout=20, check=True)
    return result.stdout


def _write_new(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8") as stream:
        stream.write(content)


def _exact_files(directory: Path, expected: dict[str, str], *, git: bool = False) -> bool:
    if directory.is_symlink() or not directory.is_dir():
        return False
    entries = {p.name for p in directory.iterdir()}
    if entries != set(expected) | ({".git"} if git else set()):
        return False
    if git and ((directory / ".git").is_symlink() or not (directory / ".git").is_dir()):
        return False
    for name, content in expected.items():
        path = directory / name
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
                or path.read_text(encoding="utf-8") != content):
            return False
    return True


def prepare(name: str) -> dict[str, Any]:
    home, repo = _paths(name)
    (PROJECT / "tmp").mkdir(mode=0o700, exist_ok=True)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    mount = subprocess.run(
        ["/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-T", str(ROOT)],
        env=ENV, capture_output=True, text=True, timeout=10, check=True,
    )
    if mount.stdout.strip() != "ext4":
        raise PilotError("pilot_requires_ext4")
    home.mkdir(mode=0o700)  # Never reuse, overwrite or delete an existing pilot.
    repo.mkdir(mode=0o700)
    reviewer = home / "reviewer-codex"
    reviewer.mkdir(mode=0o700)
    for filename, contents in REVIEWER_FILES.items():
        _write_new(reviewer / filename, contents)
    for filename, contents in BASE_FILES.items():
        _write_new(repo / filename, contents)
    _git(repo, "init", "--quiet", "--initial-branch=main")
    _git(repo, "add", "--", *sorted(BASE_FILES))
    _git(repo, "commit", "--quiet", "-m", "Synthetic pilot base")
    revision = _git(repo, "rev-parse", "HEAD").strip()
    if revision != BASE_REVISION:
        raise PilotError("unexpected_fixture_revision")
    manifest = make_manifest(repo, revision)
    _write_new(home / "manifest.json", json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    return {"status": "prepared", "base_revision": revision, "runtime_allowed": False}


def policy() -> dict[str, Any]:
    return load_json((PROJECT / "config/agent-policy.json").read_text(encoding="utf-8"))


def make_manifest(repo: Path, revision: str) -> dict[str, Any]:
    manifest = load_json((PROJECT / "config/example-task.json").read_text(encoding="utf-8"))
    manifest.update(copy.deepcopy(policy()["roles"]["worker"]))
    manifest.update({
        "task_id": "synthetic-pilot", "approved_plan_ref": "synthetic-plan",
        "target_repository": str(repo), "target_base_revision": revision,
        "review_revision": None, "role": "worker",
        "allowed_file_scope": ["normalizer.py", "test_normalizer.py"],
        "required_checks": ["unit-tests"], "retry_limit": 0, "previous_provider_error": "none",
    })
    return manifest


@dataclass(frozen=True)
class SyntheticAuthorization:
    """Fixture only: not authenticated, expiring, replay-protected or valid for live use."""
    manifest_sha256: str
    policy_sha256: str
    revision: str
    provider: str
    model: str
    scope: tuple[str, ...]
    max_calls: int


def synthetic_authorization(manifest: dict[str, Any], rules: dict[str, Any]) -> SyntheticAuthorization:
    return SyntheticAuthorization(digest(manifest), digest(rules), manifest["target_base_revision"],
                                  manifest["provider"], manifest["model"],
                                  tuple(manifest["allowed_file_scope"]), 3)


def authorization_matches(auth: SyntheticAuthorization | None, manifest: dict[str, Any],
                          rules: dict[str, Any]) -> bool:
    return isinstance(auth, SyntheticAuthorization) and auth == synthetic_authorization(manifest, rules)


def read_manifest(name: str) -> dict[str, Any]:
    home, _ = _paths(name)
    path = home / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise PilotError("manifest_missing_or_unsafe")
    data = load_json(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise PilotError("invalid_manifest")
    return data


def namespace_fixture(home: Path) -> str:
    """Probe a decoy only; chroot plus namespaces is not a reviewed sandbox."""
    if not Path("/usr/bin/unshare").is_file():
        return "unavailable"
    code = (
        "import os,sys\n"
        "root,decoy,network=sys.argv[1:]\n"
        "different=os.readlink('/proc/self/ns/net') != network\n"
        "os.chroot(root)\n"
        "os.chdir('/')\n"
        "ok=open('/workspace/input', encoding='utf-8').read() == 'fixture'\n"
        "try:\n"
        " open(decoy, encoding='utf-8')\n"
        "except FileNotFoundError:\n"
        " hidden=True\n"
        "else:\n"
        " hidden=False\n"
        "sys.exit(0 if ok and hidden and different else 1)\n"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="namespace-probe-", dir=home) as temp:
            directory = Path(temp)
            root = directory / "root"
            root.mkdir()
            (root / "workspace").mkdir()
            _write_new(root / "workspace/input", "fixture")
            decoy = directory / "decoy"
            _write_new(decoy, "not-a-secret")
            network = os.readlink("/proc/self/ns/net")
            result = subprocess.run(
                ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net",
                 sys.executable, "-I", "-B", "-c", code, str(root), str(decoy), network],
                cwd=home, env=ENV, capture_output=True, timeout=15, check=False,
            )
            return "decoy_probe_passed_not_a_sandbox" if result.returncode == 0 else "unavailable"
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def readiness(name: str, manifest: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    from ..isolation.launcher import DIMENSIONS
    from ..reviewer_runtime.launcher import DIMENSIONS as REVIEWER_DIMENSIONS

    home, repo = _paths(name)
    try:
        reviewer_fixture = _exact_files(home / "reviewer-codex", REVIEWER_FILES)
        revision_matches = (_exact_files(repo, BASE_FILES, git=True)
                            and _git(repo, "rev-parse", "HEAD").strip() == BASE_REVISION
                            and manifest.get("target_base_revision") == BASE_REVISION
                            and manifest.get("target_repository") == str(repo)
                            and not _git(repo, "status", "--porcelain"))
        candidate_ok = _candidate_identity() is None
    except (OSError, UnicodeError, subprocess.SubprocessError):
        reviewer_fixture = revision_matches = candidate_ok = False
    contracts: dict[str, str] = {}
    for role in ("worker", "reviewer"):
        try:
            result = _inspect(role, rules["roles"][role]) if candidate_ok else None
            matches = bool(
                result and result["profile_matches"] is True and result["command_matches"] is True
                and result["declared_mcp"] is False
                and (role != "worker" or (
                    result["managed_path_matches"] is True
                    and result["generation_probe_matches"] is True
                    and result["native_permissions"] == NATIVE_WORKER
                ))
            )
        except (OSError, KeyError, TypeError):
            matches = False
        contracts[role] = "verified" if matches else "blocked"
    try:
        admission = evaluate(manifest, rules, mock_approval(manifest, rules,
                             manifest.get("target_base_revision", "")))
        admitted = admission["decision"] == "accepted_dry_run"
    except (TypeError, ValueError, KeyError):
        admitted = False
    return {
        "runtime_allowed": False, "live_ready": False,
        "checks": {
            "controller_admission": "verified" if admitted else "blocked",
            "human_authorization": "blocked",
            "candidate_identity": "verified" if candidate_ok else "blocked",
            "opencode_compatibility": "unverified",
            "worker_isolation": "blocked",
            "reviewer_isolation": "blocked",
            "mcp_plugin_configuration": "unverified",
            "repository_revision_binding": "verified" if revision_matches else "blocked",
            "quality_gates": "unverified",
            "cost_policy": "unverified",
            "stop_recovery": "unverified",
        },
        "synthetic_reviewer_config": "verified" if reviewer_fixture else "blocked",
        "synthetic_candidate_builder_contracts": contracts,
        "isolation_checks": dict.fromkeys(DIMENSIONS, "unverified"),
        "reviewer_checks": dict.fromkeys(REVIEWER_DIMENSIONS, "unverified"),
        "namespace_fixture": namespace_fixture(home),
        "role_environment_spec": {
            "worker": "dedicated_home_xdg_workspace_and_os_network_isolation_required",
            "reviewer": "dedicated_codex_home_read_only_and_effective_inventory_required",
        },
    }


def run(name: str, manifest: dict[str, Any], rules: dict[str, Any],
        auth: SyntheticAuthorization | None) -> dict[str, Any]:
    _, repo = _paths(name)
    report: dict[str, Any] = {
        "status": "rejected", "reason": "admission_rejected", "runtime_allowed": False,
        "mode": "synthetic_only", "actual_model_calls": 0, "planner": "not_run",
        "worker": "not_run", "quality_gate": "not_run", "reviewer": "not_run",
        "diff_sha256": None, "base_revision": None,
    }
    try:
        if auth is None:
            report["reason"] = "synthetic_authorization_missing"
            return report
        approval = mock_approval(manifest, rules, manifest.get("target_base_revision", ""))
        decision = evaluate(manifest, rules, approval)
        if decision["decision"] != "accepted_dry_run":
            return report
        if not authorization_matches(auth, manifest, rules):
            report["reason"] = "synthetic_authorization_mismatch"
            return report
        if (manifest["role"] != "worker" or manifest["target_repository"] != str(repo)
                or manifest["allowed_file_scope"] != ["normalizer.py", "test_normalizer.py"]
                or manifest["required_checks"] != ["unit-tests"] or manifest["retry_limit"] != 0):
            report["reason"] = "pilot_contract_mismatch"
            return report
        if not _exact_files(repo, BASE_FILES, git=True):
            report["reason"] = "unexpected_files_or_contents"
            return report
        head = _git(repo, "rev-parse", "HEAD").strip()
        if (head != BASE_REVISION or head != manifest["target_base_revision"]
                or _git(repo, "status", "--porcelain")):
            report["reason"] = "revision_or_worktree_mismatch"
            return report
        report["base_revision"] = head
        report["planner"] = "mock_plan_fixed"
        for filename, contents in PATCH_FILES.items():
            # Only prevalidated fixed regular files in the pilot repo are writable.
            (repo / filename).write_text(contents, encoding="utf-8")
        report["worker"] = "mock_patch_applied"
        expected = dict(BASE_FILES)
        expected.update(PATCH_FILES)
        if not _exact_files(repo, expected, git=True):
            report["reason"] = "unexpected_files_or_contents"
            return report
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", str(repo)],
            cwd=repo, env=ENV, capture_output=True, timeout=30, check=False,
        )
        if result.returncode != 0:
            report["status"] = "failed"
            report["reason"] = "quality_gate_failed"
            report["quality_gate"] = "failed"
            return report
        report["quality_gate"] = "passed"
        if not _exact_files(repo, expected, git=True) or _git(repo, "rev-parse", "HEAD").strip() != head:
            report["reason"] = "unexpected_files_or_contents"
            return report
        diff = _git(repo, "diff", "--no-ext-diff", "--no-textconv", "--binary", "--",
                    "normalizer.py", "test_normalizer.py")
        report["diff_sha256"] = hashlib.sha256(diff.encode()).hexdigest()
        report["reviewer"] = "mock_approved_fixed_patch"
        report["status"] = "passed"
        report["reason"] = "synthetic_workflow_passed"
        return report
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        report["reason"] = "synthetic_check_error"
        return report


def save_report(name: str, report: dict[str, Any]) -> None:
    home, _ = _paths(name)
    # Do not overwrite previous results or follow symlinks.
    _write_new(home / "report.json", json.dumps(report, sort_keys=True, indent=2) + "\n")


def read_report(name: str) -> dict[str, Any]:
    """Reject modified report data rather than echoing arbitrary content."""
    home, _ = _paths(name)
    path = home / "report.json"
    if path.is_symlink() or not path.is_file():
        raise PilotError("unsafe_report")
    data = load_json(path.read_text(encoding="utf-8"))
    choices = {
        "status": {"passed", "failed", "rejected"},
        "reason": {"admission_rejected", "synthetic_authorization_missing",
                   "synthetic_authorization_mismatch", "pilot_contract_mismatch",
                   "unexpected_files_or_contents", "revision_or_worktree_mismatch",
                   "quality_gate_failed", "synthetic_workflow_passed", "synthetic_check_error"},
        "mode": {"synthetic_only"},
        "planner": {"not_run", "mock_plan_fixed"},
        "worker": {"not_run", "mock_patch_applied"},
        "quality_gate": {"not_run", "passed", "failed"},
        "reviewer": {"not_run", "mock_approved_fixed_patch"},
    }
    if not isinstance(data, dict) or set(data) != set(choices) | {
        "runtime_allowed", "actual_model_calls", "base_revision", "diff_sha256",
    }:
        raise PilotError("unsafe_report")
    if any(not isinstance(data[key], str) or data[key] not in values
           for key, values in choices.items()):
        raise PilotError("unsafe_report")
    diff = data["diff_sha256"]
    if (data["runtime_allowed"] is not False or type(data["actual_model_calls"]) is not int
            or data["actual_model_calls"] != 0
            or data["base_revision"] not in (None, BASE_REVISION)
            or (diff is not None and (not isinstance(diff, str)
                                      or not re.fullmatch(r"[0-9a-f]{64}", diff)))):
        raise PilotError("unsafe_report")
    return data
