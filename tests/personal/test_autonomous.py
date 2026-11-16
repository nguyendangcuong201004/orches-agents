"""End-to-end autonomous tests with mock providers and local commands only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from orches_controller import autonomous, personal


@pytest.fixture
def inputs(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    personal._git(repo, ["init", "-b", "main"])
    (repo / "README.md").write_text("# Fixture\n", encoding="utf-8")
    personal._git(repo, ["add", "README.md"])
    personal._git(repo, ["commit", "-m", "baseline"])
    task = tmp_path / "task.md"
    task.write_text("Create the mock fixture and update README.\n", encoding="utf-8")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "allowed_paths": ["README.md", "orches_mock_change.md"],
        "validation_commands": [{"argv": [sys.executable, "-c", "print('validation ok')"], "timeout_seconds": 5}],
    }), encoding="utf-8")
    return repo, task, config, tmp_path / "run"


def start(inputs):
    repo, task, config, run = inputs
    return autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run, mock=True)


def test_cli_mock_end_to_end_and_duplicate_resume(inputs):
    repo, task, config, run = inputs
    env = dict(os.environ, PYTHONPATH=str(personal.CONTROLLER_ROOT / "src"))
    result = subprocess.run(
        [str(personal.CONTROLLER_ROOT / "scripts/personal.sh"), "autonomous", "--repo", str(repo),
         "--task", str(task), "--config", str(config), "--run-dir", str(run), "--mock"],
        text=True, capture_output=True, env=env, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Review verdict: approved" in result.stdout
    state = json.loads((run / "autonomous.json").read_text())
    assert all(state["stages"][name]["status"] == "complete" for name in autonomous.STAGES)
    assert not (run / "plan.approval.json").exists()
    assert state["mode"] == "autonomous-mock"
    assert state["authorization"]["scope"]["worker_shell"] is False
    assert state["authorization"]["scope"]["publication"] == "none"
    assert personal._repo_info(repo).status == ""
    assert personal._git(repo, ["rev-list", "--count", "HEAD"]).stdout.strip() == "1"
    validation = json.loads((run / "validation.json").read_text())
    assert validation["results"][0]["exit_code"] == 0
    assert validation["results"][0]["stdout"] == "validation ok\n"
    prompt = (run / "review.prompt.md").read_text()
    assert (run / "changes.patch").read_text() in prompt
    assert (run / "validation.json").read_text() in prompt
    assert state["review"]["diff_sha256"] == state["diff_sha256"]
    assert "review: complete" in autonomous.status(run_dir=run)
    with patch.object(autonomous, "_plan", side_effect=AssertionError("repeated")), \
         patch.object(autonomous, "_worker", side_effect=AssertionError("repeated")), \
         patch.object(autonomous, "_validation", side_effect=AssertionError("repeated")), \
         patch.object(autonomous, "_review", side_effect=AssertionError("repeated")):
        assert autonomous.resume(run_dir=run)["review"]["verdict"] == "approved"


def test_failing_validation_stops_before_review(inputs):
    _, _, config, run = inputs
    data = json.loads(config.read_text())
    data["validation_commands"][0]["argv"] = [sys.executable, "-c", "raise SystemExit(9)"]
    config.write_text(json.dumps(data))
    with pytest.raises(personal.WorkflowError, match="validation failed"):
        start(inputs)
    state = json.loads((run / "autonomous.json").read_text())
    assert state["stages"]["validation"]["status"] == "failed"
    assert json.loads((run / "validation.json").read_text())["results"][0]["exit_code"] == 9
    assert not (run / "review.md").exists()
    with pytest.raises(personal.WorkflowError, match="failed attempt"):
        autonomous.resume(run_dir=run)
    result = subprocess.run(
        [str(personal.CONTROLLER_ROOT / "scripts/personal.sh"), "autonomous-resume", "--run-dir", str(run)],
        text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 2
    assert "failed attempt" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("artifact", ["task.md", "plan.json", "changes.patch", "validation.json", "review.md"])
def test_tampered_artifacts_rejected(inputs, artifact):
    start(inputs)
    run = inputs[-1]
    with (run / artifact).open("a") as stream:
        stream.write("tampering\n")
    with pytest.raises(personal.WorkflowError):
        autonomous.resume(run_dir=run)


def test_authorization_tampering_rejected_even_after_rehash(inputs):
    start(inputs)
    run = inputs[-1]
    auth_path = run / "authorization.json"
    record = json.loads(auth_path.read_text())
    record["scope"]["allowed_paths"].append("other.txt")
    from orches_controller.autonomous_policy import scope_digest
    record["sha256"] = scope_digest(record["scope"])
    auth_path.write_text(json.dumps(record))
    with pytest.raises(personal.WorkflowError, match="authorization changed"):
        autonomous.resume(run_dir=run)


def test_unapproved_plan_paths_stop_before_worker(inputs):
    _, _, config, run = inputs
    data = json.loads(config.read_text())
    data["allowed_paths"] = ["README.md"]
    config.write_text(json.dumps(data))
    with pytest.raises(personal.WorkflowError, match="not authorized"):
        start(inputs)
    assert not (run / "worktree").exists()


def test_unapproved_worker_change_stops_before_validation(inputs):
    original = personal._mock_worker
    def unsafe(worktree, task_sha, base):
        report, paths = original(worktree, task_sha, base)
        (worktree / "unapproved.txt").write_text("no\n")
        return report, paths
    with patch.object(personal, "_mock_worker", unsafe), pytest.raises(personal.WorkflowError, match="not authorized"):
        start(inputs)
    assert not (inputs[-1] / "validation.json").exists()


def test_validation_cannot_modify_reviewed_diff(inputs):
    _, _, config, run = inputs
    data = json.loads(config.read_text())
    data["validation_commands"][0]["argv"] = [sys.executable, "-c", "open('README.md','a').write('change')"]
    config.write_text(json.dumps(data))
    with pytest.raises(personal.WorkflowError, match="diff changed"):
        start(inputs)
    assert not (run / "review.md").exists()


def test_resume_after_completed_stage_does_not_repeat_planner(inputs):
    original = personal._event
    def interrupt(run, message):
        original(run, message)
        if message == "autonomous plan complete":
            raise KeyboardInterrupt
    with patch.object(personal, "_event", interrupt), pytest.raises(KeyboardInterrupt):
        start(inputs)
    with patch.object(autonomous, "_plan", side_effect=AssertionError("repeated Planner")):
        state = autonomous.resume(run_dir=inputs[-1])
    assert state["review"]["verdict"] == "approved"


def test_inflight_stage_is_never_repeated(inputs):
    with patch.object(autonomous, "_worker", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        start(inputs)
    state = json.loads((inputs[-1] / "autonomous.json").read_text())
    assert state["stages"]["worker"]["status"] == "running"
    assert "worker: running" in autonomous.status(run_dir=inputs[-1])
    with pytest.raises(personal.WorkflowError, match="interrupted"):
        autonomous.resume(run_dir=inputs[-1])


def test_mock_does_not_call_real_providers(inputs):
    with patch.object(personal, "_run_provider", side_effect=AssertionError("real provider")):
        start(inputs)


def test_completed_review_rejects_changed_worktree(inputs):
    start(inputs)
    run = inputs[-1]
    (run / "worktree" / "README.md").write_text("changed after review\n")
    with pytest.raises(personal.WorkflowError, match="diff changed"):
        autonomous.resume(run_dir=run)


def test_lock_refuses_duplicate_execution(inputs):
    start(inputs)
    run = inputs[-1]
    with autonomous._lock(run), pytest.raises(personal.WorkflowError, match="already active"):
        autonomous.resume(run_dir=run)


def test_mock_blocked_verdict_is_not_reinterpreted(inputs):
    with patch.object(personal, "_mock_review", return_value="Final verdict: blocked\n"):
        state = start(inputs)
    assert state["review"]["verdict"] == "blocked"
    assert autonomous.resume(run_dir=inputs[-1])["review"]["verdict"] == "blocked"


def test_mode_tampering_cannot_switch_to_real(inputs):
    start(inputs)
    path = inputs[-1] / "autonomous.json"
    state = json.loads(path.read_text())
    state["mode"] = "autonomous-real"
    path.write_text(json.dumps(state))
    with patch.object(personal, "_run_provider", side_effect=AssertionError("real provider")), \
         pytest.raises(personal.WorkflowError, match="controller policy"):
        autonomous.resume(run_dir=inputs[-1])


def test_real_adapters_use_only_pinned_commands_without_launching(inputs):
    repo, task, config, run = inputs
    seen = {}
    def fake_provider(command, *, cwd, prompt, timeout, run, name, environment=None):
        seen[name] = command
        if name == "planner":
            personal._write_json(run / "plan.json", {
                "status": "ready", "reason": "", "files": ["README.md", "orches_mock_change.md"],
                "acceptance_criteria": ["Fixture added"], "required_tests": [0], "plan": "Implement fixture",
            })
            output = ""
        elif name == "worker":
            record = json.loads((run / "authorization.json").read_text())
            output, _ = personal._mock_worker(cwd, record["scope"]["task_sha256"], record["scope"]["base_head"])
        else:
            assert "validation ok" in prompt
            personal._write_text(run / "review.md", "Final verdict: approved\n")
            output = ""
        return personal.ProviderResult(command, 0, False, 0, output, "")
    with patch.object(autonomous, "_provider", side_effect=fake_provider), \
         patch.object(personal, "_require_executable"), patch.object(personal, "_check_codex_layer"), \
         patch.object(personal, "_run_provider", side_effect=AssertionError("real process")):
        state = autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run, mock=False)
    assert state["review"]["verdict"] == "approved"
    assert seen["planner"][seen["planner"].index("--model") + 1] == personal.PLANNER_MODEL
    assert seen["reviewer"][seen["reviewer"].index("--model") + 1] == personal.REVIEWER_MODEL
    assert seen["worker"][seen["worker"].index("--model") + 1] == personal.WORKER_MODEL
    assert "--auto" not in seen["worker"]
    agent = next((run / "opencode-xdg" / "opencode" / "agents").glob("*.md")).read_text()
    assert 'action: "shell"\n    resource: "*"\n    effect: "deny"' in agent


def test_real_provider_failure_does_not_fallback_or_retry(inputs):
    repo, task, config, run = inputs
    with patch.object(personal, "_require_executable"), patch.object(personal, "_check_codex_layer"), \
         patch.object(autonomous, "_provider", side_effect=personal.WorkflowError("unavailable")) as provider, \
         pytest.raises(personal.WorkflowError, match="unavailable"):
        autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run, mock=False)
    assert provider.call_count == 1
    with patch.object(autonomous, "_provider", side_effect=AssertionError("unexpected retry")), \
         pytest.raises(personal.WorkflowError, match="failed attempt"):
        autonomous.resume(run_dir=run)


@pytest.mark.parametrize("changes", [
    {"status": "blocked"},
    {"files": ["outside.txt"]},
    {"required_tests": [1]},
])
def test_planner_contract_fails_closed(inputs, changes):
    repo, task, config, run = inputs
    def fake_provider(command, *, cwd, prompt, timeout, run, name, environment=None):
        plan = {"status": "ready", "reason": "", "files": ["README.md"], "acceptance_criteria": ["ok"],
                "required_tests": [0], "plan": "Implement fixture"}
        plan.update(changes)
        personal._write_json(run / "plan.json", plan)
        return personal.ProviderResult(command, 0, False, 0, "", "")
    with patch.object(autonomous, "_provider", side_effect=fake_provider), \
         patch.object(personal, "_require_executable"), patch.object(personal, "_check_codex_layer"), \
         pytest.raises(personal.WorkflowError):
        autonomous.start(repo=repo, task_file=task, config_file=config, run_dir=run, mock=False)
    assert not (run / "worktree").exists()
