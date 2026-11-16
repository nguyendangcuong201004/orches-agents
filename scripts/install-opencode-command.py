#!/usr/bin/env python3
"""Opt in to installing or explicitly upgrading the known /orches command."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--upgrade", action="store_true", help="replace only a recognized orches command")
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
destination = config / "opencode" / "commands" / "orches.md"
template = (root / "integrations/opencode/orches.md").read_text(encoding="utf-8")
bridge = root / "scripts/orches-opencode.sh"
if "\n" in str(bridge) or "`" in str(bridge):
    sys.exit("Unsupported controller path: contains a newline or backtick")
content = template.replace("@BRIDGE@", str(bridge))
destination.parent.mkdir(parents=True, exist_ok=True)
if not args.upgrade:
    try:
        with destination.open("x", encoding="utf-8") as stream:
            stream.write(content)
    except FileExistsError:
        sys.exit(f"Refusing to overwrite existing command: {destination}")
else:
    if destination.is_symlink() or not destination.is_file():
        sys.exit(f"Refusing to upgrade missing or non-regular command: {destination}")
    original = destination.read_text(encoding="utf-8")
    normalized, count = re.subn(
        r"(?<=bridge at `)[^`\n]+(?=`)", "@BRIDGE@", original, count=1
    )
    digest = hashlib.sha256(normalized.encode()).hexdigest()
    known = {
        "911be7cabc8af2d059784fd6151df8ab0eac534cc9aafeb6e69b1a5d56b79769",
        hashlib.sha256(template.encode()).hexdigest(),
    }
    if count != 1 or digest not in known:
        sys.exit(f"Refusing to upgrade an unrecognized or modified command: {destination}")
    fd, name = tempfile.mkstemp(prefix=".orches-upgrade-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        if destination.is_symlink() or destination.read_text(encoding="utf-8") != original:
            sys.exit("Command changed during upgrade; refusing to overwrite")
        os.replace(name, destination)
    finally:
        if os.path.exists(name):
            os.unlink(name)
print(f"{'Upgraded' if args.upgrade else 'Installed'} {destination}")
