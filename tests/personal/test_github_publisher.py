"""Publication tests use local disposable Git and a persistent fake GitHub."""

from __future__ import annotations

import json
import subprocess
import sys
from unittest.mock import patch

import pytest

from orches_controller import autonomous, github_publisher, personal


@pytest.fixture
def inputs(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    personal._git(repo, ["init", "-b", "main"])
    (repo / "README.md").write_text("# fixture\n")
    personal._git(repo, ["add", "README.md"])
    personal._git(repo, ["commit", "-m", "baseline"])
    personal._git(repo, ["remote", "add", "origin", "https://github.com/example/project.git"])
    task = tmp_path / "task.md"
    task.write_text("Create fixture and update README.\n")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "allowed_paths": ["README.md", "orches_mock_change.md"],
        "validation_commands": [{"argv": [sys.executable, "-c", "print('ok')"], "timeout_seconds": 5}],
    }))
    return repo, task, config, tmp_path / "run"


def start(inputs, **kwargs):
    repo, task, config, run = inputs
    return autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run,
                            mock=True, publish=True, github_repo="example/project", remote="origin", **kwargs)


def test_mock_end_to_end_and_idempotent_resume(inputs):
    state = start(inputs)
    repo, _, _, run = inputs
    pub = state["publication"]
    assert pub["status"] == "complete"
    assert pub["mock"] is True
    assert pub["pr_number"] == 1
    assert pub["pr_url"] == "https://github.com/example/project/pull/1"
    assert personal._git(repo, ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"
    assert personal._git(run / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "2"
    assert (run / "publication.json").exists()
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("duplicate push")), \
         patch.object(github_publisher.MockGitHub, "create_pr", side_effect=AssertionError("duplicate PR")):
        resumed = autonomous.resume(run_dir=run)
    assert resumed["publication"]["commit_sha"] == pub["commit_sha"]


def test_single_cli_command_mock_publication(inputs):
    repo, task, config, run = inputs
    result = subprocess.run([
        str(personal.CONTROLLER_ROOT / "scripts/personal.sh"), "autonomous",
        "--repo", str(repo), "--task", str(task), "--config", str(config),
        "--run-dir", str(run), "--mock", "--publish",
        "--github-repo", "example/project", "--remote", "origin",
    ], text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Mock pull request (not created on GitHub)" in result.stdout
    assert "mock pull request" in autonomous.status(run_dir=run).lower()


def test_legacy_run_does_not_authorize_publication(inputs):
    repo, task, config, run = inputs
    state = autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run, mock=True)
    with pytest.raises(personal.WorkflowError, match="not authorized"):
        github_publisher.publish(run, state)


@pytest.mark.parametrize("verdict", ["blocked", "changes_requested"])
def test_unapproved_review_never_commits(inputs, verdict):
    with patch.object(personal, "_mock_review", return_value=f"Final verdict: {verdict}\n"), \
         pytest.raises(personal.WorkflowError, match="did not approve"):
        start(inputs)
    repo, _, _, run = inputs
    assert personal._git(run / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"
    assert not (run / "mock-github.json").exists()


def test_wrong_remote_refused(inputs):
    personal._git(inputs[0], ["remote", "set-url", "origin", "https://github.com/other/project.git"])
    with pytest.raises(personal.WorkflowError, match="remote does not match"):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()


def test_git_url_rewrites_refused(inputs):
    personal._git(inputs[0], ["config", "url.https://example.invalid/.insteadOf", "https://github.com/"])
    with pytest.raises(personal.WorkflowError, match="URL rewrites"):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()


def test_protected_or_base_branch_name_refused(inputs):
    scope = {"repo": str(inputs[0]), "remote": "origin", "github_repo": "example/project",
             "branch": "main", "base_branch": "main"}
    with pytest.raises(personal.WorkflowError, match="protected or base"):
        github_publisher._remote(scope)


@pytest.mark.parametrize("stage", ["push", "create_pr"])
def test_failed_external_operation_refuses_ambiguous_retry(inputs, stage):
    with patch.object(github_publisher.MockGitHub, stage, side_effect=personal.WorkflowError("injected failure")), \
         pytest.raises(personal.WorkflowError, match="injected failure"):
        start(inputs)
    run = inputs[-1]
    state = json.loads((run / "autonomous.json").read_text())
    sha = state["publication"]["commit_sha"]
    with patch.object(github_publisher.MockGitHub, stage, side_effect=AssertionError("duplicate action")), \
         pytest.raises(personal.WorkflowError, match="outcome is uncertain"):
        autonomous.resume(run_dir=run)
    assert json.loads((run / "autonomous.json").read_text())["publication"]["commit_sha"] == sha


def test_interruption_after_remote_action_is_reconciled(inputs):
    original = github_publisher.MockGitHub.push
    def interrupted(self, sha):
        original(self, sha)
        raise KeyboardInterrupt
    with patch.object(github_publisher.MockGitHub, "push", interrupted), pytest.raises(KeyboardInterrupt):
        start(inputs)
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("repeated push")):
        result = autonomous.resume(run_dir=inputs[-1])
    assert result["publication"]["status"] == "complete"


@pytest.mark.parametrize("operation", ["update-ref", "create_pr"])
def test_interruption_after_commit_or_pr_does_not_duplicate(inputs, operation):
    if operation == "update-ref":
        original = github_publisher._git
        def interrupted(cwd, args, **kwargs):
            value = original(cwd, args, **kwargs)
            if args[0] == "update-ref":
                raise KeyboardInterrupt
            return value
        patched = patch.object(github_publisher, "_git", interrupted)
    else:
        original_pr = github_publisher.MockGitHub.create_pr
        def interrupted_pr(self, sha, body):
            original_pr(self, sha, body)
            raise KeyboardInterrupt
        patched = patch.object(github_publisher.MockGitHub, "create_pr", interrupted_pr)
    with patched, pytest.raises(KeyboardInterrupt):
        start(inputs)
    before = json.loads((inputs[-1] / "autonomous.json").read_text())["publication"]["commit_sha"]
    with patch.object(github_publisher.MockGitHub, "create_pr",
                      side_effect=AssertionError("repeated PR")) if operation == "create_pr" else patch.object(
                          personal, "_run_provider", side_effect=AssertionError("provider")):
        result = autonomous.resume(run_dir=inputs[-1])
    assert result["publication"]["commit_sha"] == before
    assert result["publication"]["status"] == "complete"
    assert personal._git(inputs[-1] / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "2"


def test_commit_failure_never_pushes(inputs):
    original = github_publisher._git
    def failing(cwd, args, **kwargs):
        if args[0] == "commit-tree":
            raise personal.WorkflowError("injected commit failure")
        return original(cwd, args, **kwargs)
    with patch.object(github_publisher, "_git", failing), pytest.raises(personal.WorkflowError, match="commit failure"):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()
    assert personal._git(inputs[-1] / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"
    assert autonomous.resume(run_dir=inputs[-1])["publication"]["status"] == "complete"


def test_validation_failure_never_publishes(inputs):
    config = json.loads(inputs[2].read_text())
    config["validation_commands"][0]["argv"] = [sys.executable, "-c", "raise SystemExit(3)"]
    inputs[2].write_text(json.dumps(config))
    with pytest.raises(personal.WorkflowError, match="validation failed"):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()
    assert personal._git(inputs[-1] / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"


def test_changed_diff_never_publishes(inputs):
    original = autonomous._review
    def tamper(run, state, record):
        original(run, state, record)
        (run / "worktree" / "README.md").write_text("changed after review\n")
    with patch.object(autonomous, "_review", tamper), pytest.raises(personal.WorkflowError):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()
    assert personal._git(inputs[-1] / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"


def test_protected_branch_never_publishes(inputs):
    with patch.object(github_publisher.MockGitHub, "verify",
                      side_effect=personal.WorkflowError("protected branch")), \
         pytest.raises(personal.WorkflowError, match="protected branch"):
        start(inputs)
    assert not (inputs[-1] / "mock-github.json").exists()
    assert personal._git(inputs[-1] / "worktree", ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"


def test_missing_remote_after_completed_push_is_not_recreated(inputs):
    start(inputs)
    path = inputs[-1] / "mock-github.json"
    mock = json.loads(path.read_text())
    mock.pop("remote_sha")
    path.write_text(json.dumps(mock))
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("repeated push")), \
         pytest.raises(personal.WorkflowError, match="branch is missing"):
        autonomous.resume(run_dir=inputs[-1])


def test_missing_completed_pr_is_not_recreated(inputs):
    start(inputs)
    path = inputs[-1] / "mock-github.json"
    mock = json.loads(path.read_text())
    mock.pop("pr")
    path.write_text(json.dumps(mock))
    with patch.object(github_publisher.MockGitHub, "create_pr", side_effect=AssertionError("repeated PR")), \
         pytest.raises(personal.WorkflowError, match="pull request is missing"):
        autonomous.resume(run_dir=inputs[-1])


def test_remote_sha_conflict_never_pushes(inputs):
    with patch.object(github_publisher.MockGitHub, "remote_sha", return_value="1" * 40), \
         patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("unexpected push")), \
         pytest.raises(personal.WorkflowError, match="remote branch does not match"):
        start(inputs)


def test_worktree_changed_before_push_is_rejected(inputs):
    original = github_publisher.MockGitHub.remote_sha
    def tamper(self):
        (inputs[-1] / "worktree" / "README.md").write_text("changed before push\n")
        return original(self)
    with patch.object(github_publisher.MockGitHub, "remote_sha", tamper), \
         patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("pushed changed worktree")), \
         pytest.raises(personal.WorkflowError):
        start(inputs)


def test_changed_evidence_prevents_retry_after_push_failure(inputs):
    with patch.object(github_publisher.MockGitHub, "push", side_effect=personal.WorkflowError("failed push")), \
         pytest.raises(personal.WorkflowError, match="failed push"):
        start(inputs)
    with (inputs[-1] / "validation.json").open("a") as stream:
        stream.write("tampered")
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("unsafe retry")), \
         pytest.raises(personal.WorkflowError, match="validation evidence changed"):
        autonomous.resume(run_dir=inputs[-1])


def test_preexisting_staged_changes_are_not_discarded(inputs):
    original = autonomous._review
    def stage_after_review(run, state, record):
        original(run, state, record)
        personal._git(run / "worktree", ["add", "README.md"])
    with patch.object(autonomous, "_review", stage_after_review), \
         pytest.raises(personal.WorkflowError, match="staged changes"):
        start(inputs)
    assert personal._git(inputs[-1] / "worktree", ["diff", "--cached", "--name-only"]).stdout.strip() == "README.md"


def test_github_adapter_checks_identity_rules_and_never_merges(inputs):
    repo, _, _, run = inputs
    scope = {"repo": str(repo), "worktree": str(repo), "remote": "origin",
             "github_repo": "example/project", "base_branch": "main",
             "base_head": "2" * 40, "branch": "orches/personal-run", "task_sha256": "3" * 64}
    api = github_publisher.GitHub(run, scope)
    calls = []
    def fake_gh(args, *, data=None):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return json.dumps({"nameWithOwner": "example/project"})
        if args[:1] == ["api"] and "/branches/main" in args[1]:
            return json.dumps({"commit": {"sha": "2" * 40}})
        if args[:1] == ["api"] and "/rules/branches/" in args[1]:
            return "[]"
        if args[:2] == ["pr", "list"]:
            return json.dumps([{"number": 5, "url": "https://github.com/example/project/pull/5",
                                "headRefOid": "4" * 40, "baseRefName": "main",
                                "headRefName": "orches/personal-run", "state": "OPEN",
                                "headRepositoryOwner": {"login": "example"},
                                "headRepository": {"name": "project"}}])
        return ""
    with patch.object(api, "_gh", side_effect=fake_gh), patch.object(
            github_publisher, "_remote", return_value="https://github.com/example/project.git"), \
         patch.object(github_publisher, "_git", return_value=b"") as git:
        api.verify()
        api.push("4" * 40)
        assert api.find_pr("4" * 40)["number"] == 5
        api.create_pr("4" * 40, "body")
    args = git.call_args.args[1]
    assert args == ["-c", "push.followTags=false", "-c", "push.recurseSubmodules=no",
                    "-c", "push.gpgSign=false", "-c", "push.pushOption=", "push",
                    "--no-verify", "https://github.com/example/project.git",
                    f"{'4' * 40}:refs/heads/orches/personal-run"]
    assert not any("merge" in command for command in calls)
    assert any(command[:2] == ["pr", "create"] and "--head" in command for command in calls)


def test_github_branch_rules_refuse_protected_feature(inputs):
    repo, _, _, run = inputs
    scope = {"repo": str(repo), "worktree": str(repo), "remote": "origin",
             "github_repo": "example/project", "base_branch": "main",
             "base_head": "2" * 40, "branch": "orches/personal-run"}
    api = github_publisher.GitHub(run, scope)
    with patch.object(api, "_gh", side_effect=[
        "", json.dumps({"nameWithOwner": "example/project"}),
        json.dumps({"commit": {"sha": "2" * 40}}), json.dumps([{"type": "creation"}]),
    ]), pytest.raises(personal.WorkflowError, match="branch rules"):
        api.verify()
