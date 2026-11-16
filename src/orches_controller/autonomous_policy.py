"""Trusted-local autonomous scope and validation policy."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from . import personal


class PolicyError(personal.WorkflowError):
    """An autonomous authorization or validation failure."""


def _relative_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        raise PolicyError("invalid authorized path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..", ".git") for part in value.split("/")):
        raise PolicyError("authorized paths must be normalized repository-relative paths")
    if any(c in value for c in "*?[]"):
        raise PolicyError("authorized paths must be literal, not patterns")
    return value


def _sensitive_path(path: str) -> bool:
    for part in path.split("/"):
        lower = part.lower()
        if lower == ".env.example":
            continue
        if lower == ".env" or lower.startswith(".env.") or fnmatch.fnmatchcase(lower, "*.env"):
            return True
        if lower.endswith((".pem", ".key")):
            return True
    return False


def _command(command: Any) -> dict[str, Any]:
    if not isinstance(command, dict) or set(command) != {"argv", "timeout_seconds"}:
        raise PolicyError("each validation command requires only argv and timeout_seconds")
    argv = command["argv"]
    timeout = command["timeout_seconds"]
    if (
        not isinstance(argv, list)
        or not argv
        or any(not isinstance(arg, str) or not arg or "\x00" in arg for arg in argv)
    ):
        raise PolicyError("validation argv must be a nonempty list of nonempty strings")
    if not Path(argv[0]).is_absolute():
        raise PolicyError("validation executable must be an absolute path")
    name = Path(argv[0]).name.lower()
    if name in {"sh", "bash", "dash", "zsh", "fish", "ksh", "csh", "tcsh", "busybox", "env"}:
        raise PolicyError("shells and command wrappers are not allowed as validation executables")
    installers = {"pip", "pip3", "uv", "npm", "npx", "pnpm", "yarn", "poetry", "apt", "apt-get"}
    operations = {"install", "add", "sync", "upgrade", "update", "ci"}
    if ((name in installers or (name.startswith("python") and len(argv) > 2 and argv[1] == "-m" and argv[2] in installers))
            and any(arg in operations for arg in argv[1:])):
        raise PolicyError("dependency installation is not an authorized validation command")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600:
        raise PolicyError("validation timeout must be an integer between 1 and 3600 seconds")
    return {"argv": list(argv), "timeout_seconds": timeout}


def authorize(
    *,
    repo: Path,
    base_head: str,
    base_branch: str,
    task: str,
    run_dir: Path,
    allowed_paths: Sequence[str],
    validation_commands: Sequence[dict[str, Any]],
    execution_mode: str = "autonomous-mock",
    publication: str = "none",
    github_repo: str | None = None,
    remote: str | None = None,
) -> dict[str, Any]:
    """Build an exact scope; the caller must obtain explicit run authorization.

    The resulting record is trusted-local state, not a cryptographic signature
    or a security boundary. This function does not authorize manual stages.
    """
    if execution_mode not in ("autonomous-mock", "autonomous-real"):
        raise PolicyError("invalid autonomous execution mode")
    if publication not in ("none", "feature-branch-pr-only"):
        raise PolicyError("invalid publication authorization")
    if publication == "none" and (github_repo is not None or remote is not None):
        raise PolicyError("publication target requires explicit publication authorization")
    if publication != "none" and (
        not isinstance(github_repo, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+", github_repo)
        or github_repo.endswith(("/.", "/..", ".git"))
        or not isinstance(remote, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", remote)
    ):
        raise PolicyError("publication requires an explicit GitHub owner/repository and remote name")
    info = personal._repo_info(repo)
    personal._require_clean(info)
    if info.head != base_head or info.branch != base_branch or base_branch == "(detached HEAD)":
        raise PolicyError("repository base does not match the requested authorization")
    run = run_dir.expanduser().resolve()
    if not personal.RUN_ID.fullmatch(run.name):
        raise PolicyError("invalid run directory name")
    if personal._paths_overlap(run, info.root) or personal._paths_overlap(run, personal.CONTROLLER_ROOT):
        raise PolicyError("run directory must be outside both repositories")
    text = personal._validated_task(task)
    paths = [_relative_path(path) for path in allowed_paths]
    if not paths or len(set(paths)) != len(paths) or any(_sensitive_path(p) for p in paths):
        raise PolicyError("allowed paths must be unique, nonempty, and exclude sensitive files")
    commands = [_command(command) for command in validation_commands]
    if not commands:
        raise PolicyError("at least one explicitly configured validation command is required")
    if len({json.dumps(command, sort_keys=True) for command in commands}) != len(commands):
        raise PolicyError("validation commands must be unique")
    scope: dict[str, Any] = {
        "schema_version": 1,
        "policy": "trusted-local-autonomous-v1",
        "execution_mode": execution_mode,
        "repo": str(info.root),
        "base_head": info.head,
        "base_branch": info.branch,
        "task_sha256": personal._sha256_text(text),
        "run_dir": str(run),
        "worktree": str(run / "worktree"),
        "branch": f"orches/personal-{run.name}",
        "models": {
            "planner": [personal.PLANNER_MODEL, personal.PLANNER_EFFORT],
            "worker": [personal.WORKER_MODEL, personal.WORKER_VARIANT],
            "reviewer": [personal.REVIEWER_MODEL, personal.REVIEWER_EFFORT],
        },
        "allowed_paths": sorted(paths),
        "validation_commands": commands,
        "worker_shell": False,
        "publication": publication,
        "merge": False,
    }
    if publication != "none":
        scope["github_repo"] = github_repo
        scope["remote"] = remote
    return {"scope": scope, "sha256": scope_digest(scope)}


def scope_digest(scope: dict[str, Any]) -> str:
    data = json.dumps(scope, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def check_scope(record: dict[str, Any], expected: dict[str, Any]) -> None:
    """Compare against the original trusted authorization, not merely its hash."""
    if (
        not isinstance(record, dict)
        or set(record) != {"scope", "sha256"}
        or not isinstance(record["scope"], dict)
        or record["sha256"] != scope_digest(record["scope"])
        or record != expected
    ):
        raise PolicyError("autonomous authorization changed")


def check_paths(record: dict[str, Any], paths: Sequence[str]) -> None:
    allowed = set(record["scope"]["allowed_paths"])
    for path in paths:
        path = _relative_path(path)
        if _sensitive_path(path) or path not in allowed:
            raise PolicyError(f"changed path is not authorized: {path}")


def check_worktree(record: dict[str, Any], worktree: Path, *, head: str | None = None) -> None:
    scope = record["scope"]
    candidate = Path(worktree)
    if candidate.is_symlink() or not candidate.is_dir() or str(candidate.resolve()) != scope["worktree"]:
        raise PolicyError("validation worktree does not match authorization")
    top = personal._git(candidate, ["rev-parse", "--show-toplevel"]).stdout.strip()
    git_common = personal._git(candidate, ["rev-parse", "--git-common-dir"]).stdout.strip()
    repo_common = personal._git(Path(scope["repo"]), ["rev-parse", "--git-common-dir"]).stdout.strip()
    if not Path(git_common).is_absolute():
        git_common = str((candidate / git_common).resolve())
    if not Path(repo_common).is_absolute():
        repo_common = str((Path(scope["repo"]) / repo_common).resolve())
    branch = personal._git(candidate, ["symbolic-ref", "--short", "-q", "HEAD"], check=False).stdout.strip()
    if (
        Path(top).resolve() != candidate.resolve()
        or Path(git_common).resolve() != Path(repo_common).resolve()
        or branch != scope["branch"]
        or personal._worktree_head(candidate) != (head or scope["base_head"])
    ):
        raise PolicyError("validation worktree revision or branch does not match authorization")


def run_validation(
    record: dict[str, Any],
    expected: dict[str, Any],
    *,
    worktree: Path,
    command: dict[str, Any],
) -> dict[str, Any]:
    """Run one exact authorized command without shell expansion.

    This is a trusted-local runner, not a sandbox. The configured executable and
    repository can execute arbitrary code with the operator's OS privileges.
    """
    check_scope(record, expected)
    check_worktree(record, worktree)
    scope = record["scope"]
    candidate = Path(worktree)
    requested = _command(command)
    if requested not in scope["validation_commands"]:
        raise PolicyError("validation command is not authorized")
    executable = Path(requested["argv"][0])
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise PolicyError("validation executable is unavailable")
    start = time.monotonic()
    # Files instead of PIPE avoid unbounded memory consumption from test output.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            process = subprocess.Popen(
                requested["argv"],
                cwd=str(candidate),
                env=personal._provider_env(),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
        except OSError as exc:
            raise PolicyError("could not start authorized validation command") from exc
        timed_out = False
        try:
            process.wait(timeout=requested["timeout_seconds"])
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        def excerpt(stream: Any) -> str:
            stream.seek(0)
            data = stream.read(100_001)
            return data[:100_000].decode("utf-8", "replace") + (
                "\n[output truncated]\n" if len(data) > 100_000 else ""
            )
        return {
            "argv": requested["argv"],
            "exit_code": process.returncode,
            "timed_out": timed_out,
            "duration_seconds": round(time.monotonic() - start, 3),
            "stdout": excerpt(stdout),
            "stderr": excerpt(stderr),
        }
