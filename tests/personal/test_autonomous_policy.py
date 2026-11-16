"""Tests for isolated autonomous policy building blocks; no provider or network."""

from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path

import pytest

from orches_controller import autonomous_policy as policy
from orches_controller import personal


@pytest.fixture
def fixture():
    with tempfile.TemporaryDirectory(dir="/tmp/opencode", prefix="orches-policy-") as tmp:
        root = Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        personal._git(repo, ["init", "-b", "main"])
        (repo / "README.md").write_text("fixture\n", encoding="utf-8")
        personal._git(repo, ["add", "README.md"])
        personal._git(repo, ["commit", "-m", "fixture"])
        base = personal._repo_info(repo)
        run = root / "run"
        command = {"argv": [sys.executable, "-c", "print('ok')"], "timeout_seconds": 5}
        kwargs = dict(
            repo=repo,
            base_head=base.head,
            base_branch=base.branch,
            task="Implement the requested feature.",
            run_dir=run,
            allowed_paths=["README.md", "tests/test_feature.py"],
            validation_commands=[command],
        )
        yield root, repo, run, command, kwargs


def test_authorization_binds_scope_and_pinned_models(fixture):
    _, repo, run, command, kwargs = fixture
    record = policy.authorize(**kwargs)
    scope = record["scope"]
    assert scope["repo"] == str(repo)
    assert scope["worktree"] == str(run / "worktree")
    assert scope["branch"] == "orches/personal-run"
    assert scope["task_sha256"] == personal._sha256_text(kwargs["task"] + "\n")
    assert scope["models"]["worker"] == [personal.WORKER_MODEL, personal.WORKER_VARIANT]
    assert scope["worker_shell"] is False
    assert scope["merge"] is False
    assert scope["validation_commands"] == [command]
    policy.check_scope(record, copy.deepcopy(record))


def test_tampered_scope_is_rejected_even_with_recomputed_hash(fixture):
    *_, kwargs = fixture
    original = policy.authorize(**kwargs)
    modified = copy.deepcopy(original)
    modified["scope"]["models"]["worker"][0] = "some/paid-model"
    modified["sha256"] = policy.scope_digest(modified["scope"])
    with pytest.raises(policy.PolicyError, match="authorization changed"):
        policy.check_scope(modified, original)


@pytest.mark.parametrize("path", ["../secret", "/absolute", "a/../b", ".git/config", ".env", "x/file.key", "src/*.py"])
def test_rejects_unsafe_path_authorization(fixture, path):
    *_, kwargs = fixture
    kwargs["allowed_paths"] = [path]
    with pytest.raises(policy.PolicyError):
        policy.authorize(**kwargs)


def test_changed_paths_must_be_exactly_authorized(fixture):
    *_, kwargs = fixture
    record = policy.authorize(**kwargs)
    policy.check_paths(record, ["README.md", "tests/test_feature.py"])
    with pytest.raises(policy.PolicyError, match="not authorized"):
        policy.check_paths(record, ["tests/other.py"])


@pytest.mark.parametrize("command", [
    {"argv": ["pytest"], "timeout_seconds": 5},
    {"argv": ["/bin/echo"], "timeout_seconds": 0},
    {"argv": ["/bin/echo"], "timeout_seconds": True},
    {"argv": ["/bin/echo"], "timeout_seconds": 5, "shell": True},
    {"argv": ["/bin/bash", "-c", "true"], "timeout_seconds": 5},
    {"argv": ["/usr/bin/env", "bash"], "timeout_seconds": 5},
    {"argv": ["/usr/bin/npm", "install"], "timeout_seconds": 5},
    {"argv": [sys.executable, "-m", "pip", "install", "package"], "timeout_seconds": 5},
])
def test_invalid_commands_are_refused(fixture, command):
    *_, kwargs = fixture
    kwargs["validation_commands"] = [command]
    with pytest.raises(policy.PolicyError):
        policy.authorize(**kwargs)


def test_command_executes_only_in_authorized_worktree(fixture):
    _, repo, run, command, kwargs = fixture
    record = policy.authorize(**kwargs)
    worktree = run / "worktree"
    run.mkdir()
    personal._git(repo, ["worktree", "add", "-b", record["scope"]["branch"], str(worktree), kwargs["base_head"]])
    result = policy.run_validation(record, copy.deepcopy(record), worktree=worktree, command=command)
    assert result["exit_code"] == 0
    assert result["stdout"] == "ok\n"
    assert result["timed_out"] is False
    with pytest.raises(policy.PolicyError, match="not authorized"):
        policy.run_validation(record, record, worktree=worktree, command={
            "argv": [sys.executable, "-c", "print('other')"], "timeout_seconds": 5
        })
    with pytest.raises(policy.PolicyError, match="worktree"):
        policy.run_validation(record, record, worktree=run, command=command)


def test_failure_and_timeout_are_reported(fixture):
    _, repo, run, _, kwargs = fixture
    failed = {"argv": [sys.executable, "-c", "raise SystemExit(7)"], "timeout_seconds": 5}
    slow = {"argv": [sys.executable, "-c", "import time; time.sleep(10)"], "timeout_seconds": 1}
    kwargs["validation_commands"] = [failed, slow]
    record = policy.authorize(**kwargs)
    worktree = run / "worktree"
    run.mkdir()
    personal._git(repo, ["worktree", "add", "-b", record["scope"]["branch"], str(worktree), kwargs["base_head"]])
    assert policy.run_validation(record, record, worktree=worktree, command=failed)["exit_code"] == 7
    result = policy.run_validation(record, record, worktree=worktree, command=slow)
    assert result["timed_out"] is True
    assert result["exit_code"] != 0


def test_wrong_worktree_branch_is_refused(fixture):
    _, repo, run, command, kwargs = fixture
    record = policy.authorize(**kwargs)
    worktree = run / "worktree"
    run.mkdir()
    personal._git(repo, ["worktree", "add", "-b", "wrong-branch", str(worktree), kwargs["base_head"]])
    with pytest.raises(policy.PolicyError, match="revision or branch"):
        policy.run_validation(record, record, worktree=worktree, command=command)


def test_changed_base_and_dirty_repo_refused(fixture):
    _, repo, _, _, kwargs = fixture
    kwargs["base_head"] = "0" * 40
    with pytest.raises(policy.PolicyError, match="base"):
        policy.authorize(**kwargs)
    kwargs["base_head"] = personal._repo_info(repo).head
    (repo / "README.md").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(personal.WorkflowError, match="uncommitted"):
        policy.authorize(**kwargs)
