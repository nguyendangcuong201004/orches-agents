"""Prepare an owner-only, project-local runtime layout without starting CAO."""
from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from ..preflight import PROJECT

ROOT = PROJECT / "tmp/runtime-evaluation-07b3"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
DIRS = ("home", "xdg-config", "xdg-data", "xdg-cache", "cao", "codex", "temp", "logs", "tmux")
ENV_KEYS = {
    "HOME": "home", "XDG_CONFIG_HOME": "xdg-config", "XDG_DATA_HOME": "xdg-data",
    "XDG_CACHE_HOME": "xdg-cache", "CAO_HOME_DIR": "cao", "CODEX_HOME": "codex",
    "TMPDIR": "temp", "TMUX_TMPDIR": "tmux",
}
MARKER = "orches-agents runtime evaluation; no CAO server started\n"


def _root_path(name: str) -> Path:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("invalid evaluation name")
    for path in (PROJECT / "tmp", ROOT, ROOT / name):
        if path.is_symlink() or (path.exists() and path.resolve() != path):
            raise ValueError("unsafe path")
    return ROOT / name


def environment(directory: Path) -> dict[str, str]:
    result = {key: str(directory / item) for key, item in ENV_KEYS.items()}
    result.update({"PATH": "/usr/bin:/bin", "LANG": "C"})
    return result


def validate(directory: Path, actual_env: Any) -> bool:
    """Validate the *supplied* mapping; not evidence of an actual CAO process."""
    try:
        if directory != _root_path(directory.name) or directory.resolve(strict=True) != directory:
            return False
        if (ROOT.stat().st_uid != os.getuid() or stat.S_IMODE(ROOT.stat().st_mode) != 0o700
                or (PROJECT / "tmp").stat().st_uid != os.getuid()
                or stat.S_IMODE((PROJECT / "tmp").stat().st_mode) != 0o700):
            return False
        if (directory.stat().st_uid != os.getuid()
                or stat.S_IMODE(directory.stat().st_mode) != 0o700):
            return False
        if {item.name for item in directory.iterdir()} != set(DIRS) | {"LAYOUT.txt"}:
            return False
        marker = directory / "LAYOUT.txt"
        if (marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1
                or marker.stat().st_uid != os.getuid() or stat.S_IMODE(marker.stat().st_mode) != 0o600
                or marker.read_text(encoding="utf-8") != MARKER):
            return False
        for name in DIRS:
            path = directory / name
            if (path.is_symlink() or not path.is_dir() or path.resolve(strict=True) != path
                    or path.stat().st_uid != os.getuid()
                    or stat.S_IMODE(path.stat().st_mode) != 0o700 or any(path.iterdir())):
                return False
        return isinstance(actual_env, dict) and actual_env == environment(directory)
    except (OSError, UnicodeError, ValueError):
        return False


def prepare(name: str) -> dict[str, Any]:
    directory = _root_path(name)
    (PROJECT / "tmp").mkdir(mode=0o700, exist_ok=True)
    if ((PROJECT / "tmp").stat().st_uid != os.getuid()
            or stat.S_IMODE((PROJECT / "tmp").stat().st_mode) != 0o700):
        raise ValueError("unsafe temporary root")
    ROOT.mkdir(mode=0o700, exist_ok=True)
    if ROOT.stat().st_uid != os.getuid() or stat.S_IMODE(ROOT.stat().st_mode) != 0o700:
        raise ValueError("unsafe evaluation root")
    fs = subprocess.run(
        ["/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-T", str(ROOT)],
        env={"HOME": "/dev/null", "PATH": "/usr/bin:/bin"}, text=True,
        capture_output=True, timeout=10, check=True,
    )
    if fs.stdout.strip() != "ext4":
        raise ValueError("evaluation requires ext4")
    directory.mkdir(mode=0o700)
    for subdirectory in DIRS:
        (directory / subdirectory).mkdir(mode=0o700)
    with (directory / "LAYOUT.txt").open("x", encoding="utf-8") as marker:
        marker.write(MARKER)
    (directory / "LAYOUT.txt").chmod(0o600)
    if not validate(directory, environment(directory)):
        raise ValueError("layout verification failed")
    return {"status": "prepared", "layout": "project_local_ext4_owner_only",
            "actual_candidate_environment": "unverified", "runtime_allowed": False}
