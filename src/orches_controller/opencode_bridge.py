"""Small CLI bridge to the trusted-local personal workflow.

This bridge never supplies a confirmation callback or runs a real stage without
the personal controller's interactive confirmation. Task text is read from a
file, never from a shell command.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import shlex
import sys
from pathlib import Path
from typing import Sequence

from . import personal

BRIDGE = personal.CONTROLLER_ROOT / "scripts" / "orches-opencode.sh"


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
            print("For a mock plan: " + command("plan", "--request", str(request), "--dry-run"))
            print("For a real plan in an interactive terminal: " + command("plan", "--request", str(request)))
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
        return 2
    except KeyboardInterrupt:
        print("orches-opencode: interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
