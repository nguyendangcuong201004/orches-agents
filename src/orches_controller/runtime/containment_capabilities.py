"""Read-only, conservative process-containment metadata; never launches a runtime."""
from __future__ import annotations

import os
import re
import signal
from pathlib import Path, PurePosixPath
from typing import Any


def parse_cgroup2_mounts(text: str) -> list[tuple[str, str, bool]]:
    """Parse mountinfo's cgroup2 entries as (mount root, mountpoint, read-only)."""
    if not text.strip():
        raise ValueError("missing mountinfo")
    mounts = []
    for line in text.splitlines():
        parts = line.split()
        if "-" not in parts:
            raise ValueError("malformed mountinfo")
        separator = parts.index("-")
        if separator < 6 or len(parts) < separator + 4:
            raise ValueError("malformed mountinfo")
        if parts[separator + 1] != "cgroup2":
            continue
        def unescape(value: str) -> str:
            return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)
        root, target = unescape(parts[3]), unescape(parts[4])
        if not root.startswith("/") or not target.startswith("/"):
            raise ValueError("invalid mount path")
        mounts.append((root, target, "ro" in parts[5].split(",")))
    return mounts


def parse_unified_membership(text: str) -> str | None:
    matches = []
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            raise ValueError("malformed cgroup membership")
        if parts[0] == "0" and parts[1] == "":
            if not parts[2].startswith("/") or ".." in PurePosixPath(parts[2]).parts:
                raise ValueError("invalid cgroup path")
            matches.append(parts[2])
    if len(matches) > 1:
        raise ValueError("ambiguous unified membership")
    return matches[0] if matches else None


def assess_metadata(mountinfo: str, membership: str, *, writable: bool = False,
                    controllers: str | None = None, kill_file: bool = False,
                    podman: bool = False, docker: bool = False,
                    docker_socket: bool = False, pidfd_api: bool = False) -> dict[str, Any]:
    """Classify evidence, not usability; writable metadata never proves delegation."""
    result: dict[str, Any] = {
        "cgroup2_mount": "unverified", "current_membership": "unverified",
        "mount_read_only": None, "current_directory_writable": None,
        "controllers": [], "cgroup_kill_at_current_directory": "unverified",
        "delegation": "unverified", "process_container": "unverified",
        "podman_executable": "verified_available" if podman else "unavailable",
        "docker_executable": "verified_available" if docker else "unavailable",
        "docker_daemon": "unverified", "docker_socket_present": docker_socket,
        "pidfd_api": "unverified" if pidfd_api else "unavailable",
        "runtime_allowed": False, "actual_model_calls": 0,
    }
    try:
        mounts = parse_cgroup2_mounts(mountinfo)
        member = parse_unified_membership(membership)
    except ValueError:
        return result
    if not mounts:
        result["cgroup2_mount"] = "unavailable"
        return result
    result["cgroup2_mount"] = "verified_available"
    if member is None:
        return result
    result["current_membership"] = "verified_available"
    # Multiple mounts or mount-root translations require careful independent
    # review; do not silently select one or inspect a potentially wrong path.
    if len(mounts) != 1:
        return result
    root, target, readonly = mounts[0]
    try:
        relative = PurePosixPath(member).relative_to(PurePosixPath(root))
    except ValueError:
        return result
    if ".." in relative.parts:
        return result
    result["mount_read_only"] = readonly
    result["current_directory_writable"] = bool(writable and not readonly)
    result["cgroup_kill_at_current_directory"] = "verified_available" if kill_file else "unavailable"
    if controllers is not None and re.fullmatch(r"[a-z0-9_ \n-]*", controllers):
        result["controllers"] = sorted(set(controllers.split()))
    result["delegation"] = "unverified" if writable and not readonly else "requires_operator_setup"
    # The computed path is only used by the local inspection routine.
    result["_current_path"] = str(PurePosixPath(target) / relative)
    return result


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as stream:
        return stream.read(1048576)


def inspect_local_capabilities() -> dict[str, Any]:
    """Read fixed system metadata only; no subprocesses, sockets or writes."""
    try:
        mountinfo, membership = _read("/proc/self/mountinfo"), _read("/proc/self/cgroup")
    except (OSError, UnicodeError):
        mountinfo, membership = "", ""
    paths = ("/usr/bin", "/usr/local/bin", "/bin")
    def executable(name: str) -> bool:
        return any(os.path.isfile(f"{directory}/{name}") and os.access(f"{directory}/{name}", os.X_OK)
                   for directory in paths)
    docker_windows = "/mnt/c/Program Files/Docker/Docker/resources/bin/docker"
    docker = executable("docker") or (os.path.isfile(docker_windows) and os.access(docker_windows, os.X_OK))
    initial = assess_metadata(mountinfo, membership, podman=executable("podman"), docker=docker,
                              docker_socket=os.path.exists("/run/docker.sock"),
                              pidfd_api=hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"))
    current = initial.pop("_current_path", None)
    if current:
        try:
            controllers = _read(current + "/cgroup.controllers")
        except (OSError, UnicodeError):
            controllers = None
        result = assess_metadata(mountinfo, membership, writable=os.access(current, os.W_OK),
                                 controllers=controllers, kill_file=os.path.isfile(current + "/cgroup.kill"),
                                 podman=executable("podman"), docker=docker,
                                 docker_socket=os.path.exists("/run/docker.sock"),
                                 pidfd_api=hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"))
        result.pop("_current_path", None)
        return result
    return initial
