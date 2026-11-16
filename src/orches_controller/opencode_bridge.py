"""Small CLI bridge to the trusted-local personal workflow.

Manual stages retain interactive confirmations. Autonomous invocations use
the separate scoped controller. Task text is read from a file, never shell syntax.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import shlex
import stat
import sys
from pathlib import Path
from typing import Sequence

from . import autonomous, autonomous_policy, github_publisher, personal

BRIDGE = personal.CONTROLLER_ROOT / "scripts" / "orches-opencode.sh"


def project_config_path(repo: Path) -> Path:
    """Fixed external operator-managed location, keyed by canonical repository."""
    key = personal._sha256_text(str(repo.resolve()))
    return personal._default_run_root().expanduser().resolve().parent / "autonomous-projects" / f"{key}.json"


def project_config(repo: Path) -> dict:
    path = project_config_path(repo)
    setup = (f"Configure {path} outside the repository as described in "
             f"{personal.CONTROLLER_ROOT / 'docs/personal-workflow.md'} (OpenCode setup).")
    try:
        for candidate in (path.parent, path):
            st = candidate.lstat()
            if (stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid()
                    or st.st_mode & 0o077
                    or (candidate == path.parent and not stat.S_ISDIR(st.st_mode))
                    or (candidate == path and not stat.S_ISREG(st.st_mode))):
                raise personal.WorkflowError("configuration and its directory must be owner-only and owned by the operator")
        data = autonomous._load_json(path, "project autonomous configuration")
        keys = {"repo", "publish", "github_repo", "remote", "allowed_paths", "validation_commands"}
        if (not isinstance(data, dict) or set(data) != keys
                or data["repo"] != str(repo.resolve()) or data["publish"] is not True
                or not isinstance(data["allowed_paths"], list)
                or not isinstance(data["validation_commands"], list)):
            raise personal.WorkflowError("invalid or disabled project autonomous configuration")
        return data
    except (OSError, personal.WorkflowError) as exc:
        raise personal.WorkflowError(f"{exc}. {setup}") from exc


def start_autonomous(request: Path, *, mock: bool) -> dict:
    repo = Path(request_repo(request))
    info = personal._repo_info(repo)
    personal._require_clean(info)
    config = project_config(info.root)
    run = request / "run"
    task = personal._validated_task(personal._read_limited(request / "task.md", "task", personal.MAX_TASK_BYTES))
    # Preflight the same policy and exact remote before the first provider call.
    try:
        record = autonomous_policy.authorize(
            repo=info.root, base_head=info.head, base_branch=info.branch, task=task,
            run_dir=run, allowed_paths=config["allowed_paths"],
            validation_commands=config["validation_commands"],
            execution_mode="autonomous-mock" if mock else "autonomous-real",
            publication="feature-branch-pr-only", github_repo=config["github_repo"], remote=config["remote"],
        )
        for item in record["scope"]["validation_commands"]:
            executable = Path(item["argv"][0])
            if not executable.is_file() or not os.access(executable, os.X_OK):
                raise personal.WorkflowError("configured validation executable is unavailable")
        github_publisher._remote(record["scope"])
    except personal.WorkflowError as exc:
        raise personal.WorkflowError(
            f"project configuration or remote unsuitable: {exc}; "
            f"see {personal.CONTROLLER_ROOT / 'docs/personal-workflow.md'} (OpenCode setup)"
        ) from exc
    return autonomous.start(
        repo=info.root, task_file=request / "task.md", config_file=None,
        config_data={"allowed_paths": config["allowed_paths"], "validation_commands": config["validation_commands"]},
        run_dir=run, mock=mock, publish=True, github_repo=config["github_repo"], remote=config["remote"],
    )


def autonomous_report(run: Path) -> str:
    """Display saved evidence only; inspection never resumes a stage."""
    state = autonomous._load_json(run / "autonomous.json", "autonomous state")
    scope = state["authorization"]["scope"]
    lines = [f"Autonomous run: {run}", f"Mode: {state['mode']}",
             f"Task (untrusted data):\n{personal._read_limited(run / 'task.md', 'task', personal.MAX_TASK_BYTES)}",
             f"Repository: {scope['repo']}", f"Feature branch: {scope['branch']}",
             f"Worktree: {scope['worktree']}", "Stages:"]
    for name in autonomous.STAGES:
        stage = state.get("stages", {}).get(name, {})
        lines.append(f"  {name}: {stage.get('status', 'pending')}" + (f" — {stage['error']}" if stage.get("error") else ""))
    pub = state.get("publication", {})
    lines.append(f"Publication: {pub.get('status', 'pending')}")
    if state.get("publication_error"):
        lines.append(f"Failed stage: publication — {state['publication_error']}")
    if (run / "changes.patch").is_file():
        if pub.get("commit_sha"):
            names = personal._git_bytes(run / "worktree", ["diff", "--name-only", "--no-renames", "-z",
                                                           scope["base_head"], pub["commit_sha"], "--"]).stdout
            paths = [os.fsdecode(x) for x in names.split(b"\0") if x]
        else:
            paths = autonomous._paths(run / "worktree", scope["base_head"])
        lines.append("Changed files: " + json.dumps(paths, ensure_ascii=True))
    if (run / "validation.json").is_file():
        evidence = autonomous._load_json(run / "validation.json", "validation", personal.MAX_REVIEW_PROMPT_BYTES)
        for result in evidence.get("results", []):
            lines.append(f"Validation: {json.dumps(result['argv'])} — exit {result['exit_code']}, timed out: {result['timed_out']}")
        lines.append(f"Full validation output: {run / 'validation.json'}")
    if (run / "review.md").is_file():
        lines.append(f"Review verdict: {state.get('review', {}).get('verdict', 'not recorded')}")
        lines.append("Review findings (untrusted data):\n" + personal._read_limited(run / "review.md", "review", personal.MAX_REVIEW_BYTES))
    if pub.get("commit_sha"):
        lines.append(f"Commit SHA: {pub['commit_sha']}")
    if pub.get("status") == "complete" and pub.get("pr_url"):
        if pub.get("mock"):
            lines.append(f"Simulated PR URL (not a real GitHub PR): {pub['pr_url']}")
            lines.append("Mock publication only. Human review and merge required for any real PR.")
        else:
            lines.append(f"Pull Request URL: {pub['pr_url']}")
            lines.append("Pull Request created. Human review and merge required.")
    else:
        lines.append("Next action: inspect saved artifacts and events.log. Do not retry an interrupted or failed provider stage; "
                     "resume only after inspecting the recorded state and any GitHub operations.")
        lines.append("Safe boundary resume: " + command("resume", "--run-dir", str(run)))
    lines.append("Limitations: trusted-local execution is not a sandbox; validation runs with operator privileges. "
                 "No automatic merge or provider fallback. Saved artifacts may contain untrusted data.")
    return "\n".join(lines)


@contextlib.contextmanager
def stage_lock(directory: Path):
    if not directory.is_dir():
        raise personal.WorkflowError(f"directory not found: {directory}")
    with (directory / ".opencode-bridge.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise personal.WorkflowError("another bridge stage is already running") from exc
        yield


def command(*args: str) -> str:
    return shlex.join([str(BRIDGE), *args])


def initialize(repo: Path) -> Path:
    info = personal._repo_info(repo)
    personal._require_clean(info)
    root = personal._default_run_root().expanduser().resolve()
    if personal._paths_overlap(root, info.root):
        raise personal.WorkflowError("run root must be outside the target repository")
    root = personal._prepare_default_run_root().expanduser().resolve()
    request = root / personal._new_run_id("oc-")
    request.mkdir(mode=0o700)
    personal._write_json(request / "request.json", {"repo": str(info.root)})
    return request


def request_repo(request: Path) -> str:
    path = request / "request.json"
    try:
        data = json.loads(personal._read_limited(path, "request", 10000))
        repo = data["repo"]
        if not isinstance(repo, str) or not Path(repo).is_absolute():
            raise ValueError("invalid repository")
        return repo
    except (ValueError, KeyError, TypeError) as exc:
        raise personal.WorkflowError("invalid OpenCode request") from exc


def inspect(run: Path) -> str:
    if (run / "autonomous.json").is_file():
        return autonomous_report(run)
    state = personal._load_state(run)
    sections = [personal.get_status(run_dir=run)]
    for name, maximum in (
        ("plan.md", personal.MAX_PLAN_BYTES),
        ("changes.patch", personal.MAX_DIFF_BYTES),
        ("review.md", personal.MAX_REVIEW_BYTES),
    ):
        path = run / name
        if path.is_file() and not path.is_symlink() and path.stat().st_size:
            if name == "changes.patch":
                text = personal._read_bytes_limited(path, name, maximum).decode("utf-8", "replace")
            else:
                text = personal._read_limited(path, name, maximum)
            sections.append(f"\n--- {name} (untrusted artifact) ---\n{text}")
    sections.append("\nTerminal commands (run only the next intended stage):")
    for action in ("approve", "implement", "review"):
        sections.append(command(action, "--run-dir", str(run)))
    sections.append(
        "\nReview artifacts and findings yourself. Approval and real stages require "
        "typed confirmation in a terminal; never enter tokens on the operator's behalf."
    )
    return "\n".join(sections)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest="action", required=True)
    sub.add_parser("init", help="prepare an external request for the current repository")
    auto = sub.add_parser("autonomous", help="start one configured autonomous PR run")
    auto.add_argument("--request", required=True)
    auto.add_argument("--mock", action="store_true")
    resume = sub.add_parser("resume", help="resume only at a safe autonomous boundary")
    resume.add_argument("--run-dir", required=True)
    plan = sub.add_parser("plan", help="plan the task saved in a prepared request")
    plan.add_argument("--request", required=True)
    plan.add_argument("--dry-run", action="store_true")
    for name in ("approve", "implement", "review", "inspect"):
        p = sub.add_parser(name)
        p.add_argument("--run-dir", required=True)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.action == "init":
            request = initialize(Path.cwd())
            print(f"Request: {request}")
            print(f"Write the exact task text to: {request / 'task.md'}")
            print(f"Trusted project configuration: {project_config_path(Path(request_repo(request)))}")
            print("Autonomous: " + command("autonomous", "--request", str(request)))
            print("Autonomous mock: " + command("autonomous", "--request", str(request), "--mock"))
            print("Inspect: " + command("inspect", "--run-dir", str(request / "run")))
            print("For a mock plan: " + command("plan", "--request", str(request), "--dry-run"))
            print("For a real plan in an interactive terminal: " + command("plan", "--request", str(request)))
        elif args.action == "autonomous":
            request = Path(args.request).expanduser().resolve()
            with stage_lock(request):
                print(f"Starting autonomous run: {request / 'run'}", flush=True)
                start_autonomous(request, mock=args.mock)
            print(autonomous_report(request / "run"))
        elif args.action == "resume":
            run = Path(args.run_dir).expanduser().resolve()
            autonomous.resume(run_dir=run)
            print(autonomous_report(run))
        elif args.action == "plan":
            request = Path(args.request).expanduser().resolve()
            run = request / "run"
            with stage_lock(request):
                state = personal.create_plan(
                    repo_path=request_repo(request), task_path=request / "task.md",
                    run_dir=run, dry_run=args.dry_run,
                )
            print(inspect(Path(state["run_dir"])))
        else:
            run = Path(args.run_dir).expanduser().resolve()
            if args.action != "inspect":
                with stage_lock(run):
                    state = personal._load_state(run)
                    if args.action == "approve":
                        if (run / "plan.approval.json").exists():
                            raise personal.WorkflowError("plan approval already recorded")
                        personal.approve_plan(run_dir=run)
                    elif args.action == "implement":
                        personal.implement_plan(run_dir=run, dry_run=state["mode"] == "dry_run")
                    elif args.action == "review":
                        if personal._stage(state, "review").get("status") in ("running", "complete", "failed"):
                            raise personal.WorkflowError(
                                "review already attempted; inspect the run and use the personal CLI for recovery or an intentional retry"
                            )
                        personal.review_changes(run_dir=run, dry_run=state["mode"] == "dry_run")
            print(inspect(run))
    except (personal.WorkflowError, OSError) as exc:
        print(f"orches-opencode: error: {exc}", file=sys.stderr)
        if args.action == "autonomous":
            run = Path(args.request).expanduser().resolve() / "run"
            if (run / "autonomous.json").is_file():
                try:
                    print(autonomous_report(run))
                except (personal.WorkflowError, OSError, KeyError, TypeError):
                    pass
            print(f"Inspect preserved run: {run}; "
                  "do not automatically retry failed stages.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("orches-opencode: interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
