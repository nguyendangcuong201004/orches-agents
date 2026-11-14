"""Fixed synthetic terminal program for provider-free tmux lifecycle test.

This program runs inside the candidate's private namespace and:
1. Emits a predefined ready marker on stdout
2. Reads one line from stdin
3. Emits a predefined response
4. Exits cleanly with code 0

It performs NO network access, NO credential access, NO provider initialization,
and spawns NO additional processes.
"""
from __future__ import annotations

import sys

READY_MARKER = "SYNTHETIC_TERMINAL_READY\n"
EXPECTED_INPUT = "SYNTHETIC_INPUT\n"
RESPONSE = "SYNTHETIC_RESPONSE_OK\n"


def main() -> int:
    # Emit ready marker immediately
    sys.stdout.write(READY_MARKER)
    sys.stdout.flush()

    # Read exactly one line
    line = sys.stdin.readline()
    if line != EXPECTED_INPUT:
        sys.stderr.write(f"unexpected input: {line!r}\n")
        return 1

    # Emit response
    sys.stdout.write(RESPONSE)
    sys.stdout.flush()

    return 0


if __name__ == "__main__":
    sys.exit(main())