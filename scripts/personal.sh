#!/usr/bin/env bash
#
# scripts/personal.sh - trusted-local personal AI coding workflow.
#
# This wrapper runs the project module directly. It is deliberately separate
# from CAO and from the offline admission controller, and it never commits,
# pushes, merges, or opens a pull request.
#
# Usage:
#   scripts/personal.sh plan --repo PATH --task FILE [--run-dir DIR] [--dry-run]
#   scripts/personal.sh approve --run-dir DIR
#   scripts/personal.sh implement --run-dir DIR [--dry-run] [--allow-worker-shell]
#   scripts/personal.sh review --run-dir DIR [--dry-run]
#   scripts/personal.sh recover-review --run-dir DIR
#   scripts/personal.sh status --run-dir DIR
#   scripts/personal.sh demo [--cleanup]
#
# Real model stages require an interactive terminal and an explicit typed
# confirmation. Shell access for the Worker is denied unless both
# --allow-worker-shell and the separate typed confirmation are provided.
#
# Run artifacts default to ~/.local/state/orches-agents/personal-runs. Override
# with ORCHES_PERSONAL_RUN_ROOT for a deliberate relocation.
#
# Exit status:
#   0 - success
#   2 - controlled workflow error
#   130 - interrupted
#
set -u

ORCHES_PERSONAL_SOURCE="${BASH_SOURCE[0]:-$0}"
ORCHES_PERSONAL_SCRIPT_DIR="$(cd -- "$(dirname -- "$ORCHES_PERSONAL_SOURCE")" && pwd)"
ORCHES_PERSONAL_ROOT="$(cd -- "$ORCHES_PERSONAL_SCRIPT_DIR/.." && pwd)"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  printf 'personal: error: %s was not found on PATH\n' "$PYTHON" >&2
  exit 2
fi

# The module uses only the standard library and the project source tree. Do not
# forward credentials or unrelated environment values into provider processes;
# the module builds a minimal environment itself.
PYTHONPATH="$ORCHES_PERSONAL_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" \
  exec "$PYTHON" -m orches_controller.personal "$@"
