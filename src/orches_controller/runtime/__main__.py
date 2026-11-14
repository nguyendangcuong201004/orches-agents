"""Offline runtime assessment and explicit synthetic lifecycle commands."""
from __future__ import annotations

import argparse
import json
import subprocess

from .assessment import assess, infrastructure_smoke
from .candidate import candidate_health
from .layout import prepare
from .lifecycle import exercise
from .network_smoke import network_smoke
from .terminal import terminal_smoke
from .worker_preflight import worker_preflight


def main() -> int:
    parser = argparse.ArgumentParser(description="Candidate runtime assessment; never launches agents")
    parser.add_argument("action", choices=("assess", "prepare", "infrastructure-smoke", "fixture-smoke",
                                           "candidate-health", "terminal-smoke", "network-smoke",
                                           "worker-preflight"))
    parser.add_argument("--name", help="new evaluation name, required for prepare and health actions")
    args = parser.parse_args()
    if args.action in ("prepare", "infrastructure-smoke", "candidate-health", "terminal-smoke", "network-smoke") and not args.name:
        parser.error("--name is required for this action")
    if args.action == "fixture-smoke" and args.name:
        parser.error("--name is not used for this action")
    try:
        if args.action == "assess":
            result = assess(args.name)
        elif args.action == "prepare":
            result = prepare(args.name)
        elif args.action == "infrastructure-smoke":
            result = infrastructure_smoke(args.name)
        elif args.action == "candidate-health":
            result = candidate_health(args.name)
        elif args.action == "terminal-smoke":
            result = terminal_smoke(args.name)
        elif args.action == "network-smoke":
            result = network_smoke(args.name)
        elif args.action == "worker-preflight":
            result = worker_preflight()
        else:
            result = exercise()
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        if args.action in ("assess", "infrastructure-smoke"):
            return 1
        if args.action in ("candidate-health", "terminal-smoke", "network-smoke"):
            return 0 if result["status"] == "passed" else 1
        return 0 if result["status"] in ("prepared", "passed") else 1
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print('{"status":"blocked","reason":"runtime_input_or_operation_error","runtime_allowed":false}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
