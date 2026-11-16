#!/usr/bin/env bash
# Narrow bridge to the personal controller; no provider confirmation is bypassed.
set -u
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" exec "${PYTHON:-python3}" -m orches_controller.opencode_bridge "$@"
