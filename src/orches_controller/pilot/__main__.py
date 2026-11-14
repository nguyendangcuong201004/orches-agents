"""CLI for the synthetic pilot; intentionally contains no live launch command."""
from __future__ import annotations

import argparse
import json
import subprocess

from .harness import (
    PilotError,
    policy,
    prepare,
    read_manifest,
    read_report,
    readiness,
    run,
    save_report,
    synthetic_authorization,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthetic-only local pilot; no AI execution")
    parser.add_argument("action", choices=("prepare", "manifest", "readiness", "run", "report",
                                           "isolation-smoke", "reviewer-smoke"))
    parser.add_argument("--name", required=True, help="new lowercase pilot identifier")
    parser.add_argument("--mock-approval", action="store_true", help="test-only authorization")
    parser.add_argument("--isolation-smoke", action="store_true",
                        help="run fixed namespace fixture as part of readiness")
    parser.add_argument("--reviewer-smoke", action="store_true",
                        help="run fixed Reviewer fixture as part of readiness")
    args = parser.parse_args()
    if args.isolation_smoke and args.action != "readiness":
        parser.error("--isolation-smoke is only valid with readiness")
    if args.reviewer_smoke and args.action != "readiness":
        parser.error("--reviewer-smoke is only valid with readiness")
    try:
        if args.action == "prepare":
            result = prepare(args.name)
        elif args.action == "report":
            result = read_report(args.name)
        elif args.action == "isolation-smoke":
            from ..isolation.launcher import IsolationSpec, launch
            result = launch(IsolationSpec(args.name))
        elif args.action == "reviewer-smoke":
            from ..reviewer_runtime.launcher import smoke as run_reviewer_smoke
            result = run_reviewer_smoke(args.name)
        else:
            manifest = read_manifest(args.name)
            if args.action == "manifest":
                result = manifest
            elif args.action == "readiness":
                result = readiness(args.name, manifest, policy())
                if args.isolation_smoke:
                    from ..isolation.launcher import IsolationSpec, launch
                    smoke = launch(IsolationSpec(args.name))
                    result["isolation_checks"] = smoke["checks"]
                    result["isolation_smoke_status"] = smoke["status"]
                if args.reviewer_smoke:
                    from ..reviewer_runtime.launcher import smoke as reviewer_smoke
                    reviewer_result = reviewer_smoke(args.name)
                    result["reviewer_checks"] = reviewer_result["checks"]
                    result["reviewer_smoke_status"] = reviewer_result["status"]
            else:
                rules = policy()
                auth = synthetic_authorization(manifest, rules) if args.mock_approval else None
                result = run(args.name, manifest, rules, auth)
                save_report(args.name, result)
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        if args.action == "readiness":
            return 1  # Live readiness is always blocked in this task.
        if args.action == "isolation-smoke":
            return 0 if result["status"] == "success" else 1
        if args.action == "reviewer-smoke":
            return 0 if result["status"] == "passed" else 1
        return 1 if result.get("status") in ("rejected", "failed") else 0
    except (PilotError, OSError, UnicodeError, ValueError, KeyError, TypeError,
            subprocess.SubprocessError):
        print('{"reason":"pilot_input_or_operation_error","runtime_allowed":false,"status":"rejected"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
