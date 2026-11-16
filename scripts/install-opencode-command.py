#!/usr/bin/env python3
"""Opt in to installing the /orches command without overwriting anything."""
import os
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
destination = config / "opencode" / "commands" / "orches.md"
template = (root / "integrations/opencode/orches.md").read_text(encoding="utf-8")
bridge = root / "scripts/orches-opencode.sh"
if "\n" in str(bridge) or "`" in str(bridge):
    sys.exit("Unsupported controller path: contains a newline or backtick")
destination.parent.mkdir(parents=True, exist_ok=True)
try:
    with destination.open("x", encoding="utf-8") as stream:
        stream.write(template.replace("@BRIDGE@", str(bridge)))
except FileExistsError:
    sys.exit(f"Refusing to overwrite existing command: {destination}")
print(f"Installed {destination}")
