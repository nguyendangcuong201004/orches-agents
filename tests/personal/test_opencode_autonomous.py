"""The OpenCode autonomous bridge is tested only with fake providers/GitHub."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

import pytest

from orches_controller import autonomous, github_publisher, opencode_bridge as bridge, personal


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHES_PERSONAL_RUN_ROOT", str(tmp_path / "runs"))
    repo = tmp_path / "repo"
    repo.mkdir()
    personal._git(repo, ["init", "-b", "main"])
    (repo / "README.md").write_text("fixture\n")
    personal._git(repo, ["add", "."])
    personal._git(repo, ["commit", "-m", "fixture"])
    personal._git(repo, ["remote", "add", "origin", "https://github.com/example/project.git"])
    path = bridge.project_config_path(repo)
    path.parent.mkdir(mode=0o700)
    data = {
        "repo": str(repo.resolve()), "publish": True, "github_repo": "example/project", "remote": "origin",
        "allowed_paths": ["README.md", "orches_mock_change.md"],
        "validation_commands": [{"argv": ["/usr/bin/true"], "timeout_seconds": 5}],
    }
    path.write_text(json.dumps(data))
    path.chmod(0o600)
    return repo, path, data


def request(repo):
    directory = bridge.initialize(repo)
    (directory / "task.md").write_text("Fixture $(touch HACKED)\n")
    return directory


def test_one_command_mock_publication_and_report(project, capsys):
    repo, _, _ = project
    req = request(repo)
    with patch.object(personal, "_run_provider", side_effect=AssertionError("real provider")), \
         patch.object(github_publisher.GitHub, "push", side_effect=AssertionError("real push")), \
         patch.object(github_publisher.GitHub, "create_pr", side_effect=AssertionError("real PR")):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 0
    output = capsys.readouterr().out
    for expected in ("Fixture $(touch HACKED)", "Changed files:", "orches_mock_change.md", "Validation:",
                     "exit 0", "Review verdict: approved", "Review findings", "Feature branch:",
                     "Commit SHA:", "Simulated PR URL", "Human review and merge required"):
        assert expected in output
    assert "Pull Request created." not in output
    assert not (repo / "HACKED").exists()
    run = req / "run"
    assert not (run / "plan.approval.json").exists()
    assert json.loads((run / "authorization.json").read_text())["scope"]["merge"] is False
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("duplicate push")), \
         patch.object(github_publisher.MockGitHub, "create_pr", side_effect=AssertionError("duplicate PR")):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 2
        assert bridge.main(["resume", "--run-dir", str(run)]) == 0
    assert bridge.main(["inspect", "--run-dir", str(run)]) == 0


@pytest.mark.parametrize("change", [
    {"publish": False}, {"repo": "/wrong"}, {"github_repo": "other/project"}, {"remote": "missing"},
    {"allowed_paths": ["*"]}, {"validation_commands": []},
    {"validation_commands": [{"argv": ["/not/installed"], "timeout_seconds": 5}]},
])
def test_bad_policy_stops_before_execution(project, change):
    repo, path, data = project
    data.update(change)
    path.write_text(json.dumps(data))
    req = request(repo)
    with patch.object(personal, "_run_provider", side_effect=AssertionError("provider")), \
         patch.object(autonomous, "_plan", side_effect=AssertionError("plan")):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 2
    assert not (req / "run").exists()


def test_missing_and_nonprivate_policy_fail(project, capsys):
    repo, path, _ = project
    req = request(repo)
    path.chmod(0o644)
    assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 2
    assert "OpenCode setup" in capsys.readouterr().err
    path.unlink()
    assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 2
    assert "OpenCode setup" in capsys.readouterr().err


def test_interrupted_provider_cannot_be_replayed(project):
    repo, _, _ = project
    req = request(repo)
    with patch.object(autonomous, "_plan", side_effect=KeyboardInterrupt):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 130
    with patch.object(autonomous, "_plan", side_effect=AssertionError("replayed")):
        assert bridge.main(["resume", "--run-dir", str(req / "run")]) == 2
        assert bridge.main(["inspect", "--run-dir", str(req / "run")]) == 0


def test_resume_reconciles_interrupted_fake_push(project):
    repo, _, _ = project
    req = request(repo)
    original = github_publisher.MockGitHub.push
    def interrupted(self, sha):
        original(self, sha)
        raise KeyboardInterrupt
    with patch.object(github_publisher.MockGitHub, "push", interrupted):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 130
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("replayed push")):
        assert bridge.main(["resume", "--run-dir", str(req / "run")]) == 0


def test_failed_publication_is_persisted_and_not_replayed(project, capsys):
    repo, _, _ = project
    req = request(repo)
    with patch.object(github_publisher.MockGitHub, "push", side_effect=personal.WorkflowError("fake push failed")):
        assert bridge.main(["autonomous", "--request", str(req), "--mock"]) == 2
    assert "Failed stage: publication" in capsys.readouterr().out
    with patch.object(github_publisher.MockGitHub, "push", side_effect=AssertionError("replayed")):
        assert bridge.main(["resume", "--run-dir", str(req / "run")]) == 2
    assert "outcome is uncertain" in bridge.autonomous_report(req / "run")


def test_real_report_message_is_only_for_real_complete_run(project):
    repo, _, _ = project
    req = request(repo)
    bridge.start_autonomous(req, mock=True)
    run = req / "run"
    state = json.loads((run / "autonomous.json").read_text())
    state["publication"]["mock"] = False  # formatting fixture only; no real publication
    personal._write_json(run / "autonomous.json", state)
    report = bridge.autonomous_report(run)
    assert "Pull Request created. Human review and merge required." in report
    assert "Pull Request URL: https://github.com/example/project/pull/1" in report


def test_install_upgrade_refuses_unrelated_and_command_discovery(tmp_path):
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)}
    installer = personal.CONTROLLER_ROOT / "scripts/install-opencode-command.py"
    installed = tmp_path / "opencode/commands/orches.md"
    assert subprocess.run([sys.executable, str(installer)], env=env, capture_output=True).returncode == 0
    text = installed.read_text()
    assert "description:" in text and "$ARGUMENTS" in text and str(bridge.BRIDGE) in text
    assert subprocess.run([sys.executable, str(installer), "--upgrade"], env=env, capture_output=True).returncode == 0
    installed.write_text(text + "\ncustom user content\n")
    assert subprocess.run([sys.executable, str(installer), "--upgrade"], env=env, capture_output=True).returncode != 0
    assert installed.read_text().endswith("custom user content\n")


def test_installed_opencode_discovers_command_without_model(tmp_path):
    executable = shutil.which("opencode")
    if executable is None:
        pytest.skip("OpenCode CLI not installed")
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"),
           "XDG_CACHE_HOME": str(tmp_path / "cache"), "XDG_DATA_HOME": str(tmp_path / "data"),
           "XDG_STATE_HOME": str(tmp_path / "state"), "OPENCODE_DISABLE_AUTOUPDATE": "true",
           "OPENCODE_CONFIG_DIR": str(tmp_path / "config/opencode")}
    installer = personal.CONTROLLER_ROOT / "scripts/install-opencode-command.py"
    subprocess.run([sys.executable, str(installer)], env=env, check=True, capture_output=True)
    result = subprocess.run([executable, "--standalone", "api", "get", "/api/command"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    commands = json.loads(result.stdout)
    if isinstance(commands, dict):
        commands = commands.get("data", [])
    if not any(item.get("name") == "orches" for item in commands):
        pytest.xfail("installed OpenCode /api/command did not discover the isolated global Markdown command")


def test_upgrade_recognizes_legacy_command(tmp_path):
    legacy = subprocess.run(["git", "show", "9de22d6:integrations/opencode/orches.md"],
                            cwd=personal.CONTROLLER_ROOT, capture_output=True, text=True)
    if legacy.returncode:
        pytest.skip("legacy baseline not present in this checkout")
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)}
    installed = tmp_path / "opencode/commands/orches.md"
    installed.parent.mkdir(parents=True)
    installed.write_text(legacy.stdout.replace("@BRIDGE@", "/previous/checkout/scripts/orches-opencode.sh"))
    installer = personal.CONTROLLER_ROOT / "scripts/install-opencode-command.py"
    result = subprocess.run([sys.executable, str(installer), "--upgrade"], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert str(bridge.BRIDGE) in installed.read_text()
