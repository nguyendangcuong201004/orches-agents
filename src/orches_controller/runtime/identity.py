"""Read-only candidate artifact and installed dependency inventory checks."""
from __future__ import annotations

import hashlib
import re
import subprocess
import zipfile
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

from .. import preflight

ORIGIN = "https://github.com/awslabs/cli-agent-orchestrator.git"
INVENTORY_SHA256 = "4ec93ec748495459793cf295d6015636c6f44015fefb6be96f16cad2b57cb466"
SERVER_WRAPPER_SHA256 = "1bb33eef02d448b9a4f6f1a19138b821e1145cad95977a12265bd130b0864117"
BUILTIN_PLUGINS = frozenset({
    "claude_code_memory", "codex_memory", "event_log_publisher", "kiro_cli_memory", "mcp_apps",
})


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _additional_wheel_files_match() -> bool:
    root = preflight.CANDIDATE
    wheel_dir = root / "xdg-cache/uv"
    wheels = list(wheel_dir.rglob("cli_agent_orchestrator-2.5.4-py3-none-any.whl"))
    if len(wheels) != 1:
        return False
    site = root / "venv/lib/python3.13/site-packages"
    package = site / "cao_workflow"
    if package.resolve(strict=True) != package:
        return False
    with zipfile.ZipFile(wheels[0]) as archive:
        members = {name for name in archive.namelist()
                   if name.startswith("cao_workflow/") and not name.endswith("/")}
        installed = {str(path.relative_to(site)) for path in package.rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts and not path.name.endswith(".pyc")}
        if not members or installed != members:
            return False
        members.update({
            "cli_agent_orchestrator-2.5.4.dist-info/METADATA",
            "cli_agent_orchestrator-2.5.4.dist-info/entry_points.txt",
            "cli_agent_orchestrator-2.5.4.dist-info/WHEEL",
        })
        return all(not (site / name).is_symlink() and (site / name).resolve().is_relative_to(site) and
                   (site / name).read_bytes() == archive.read(name) for name in members)


def inventory() -> dict[str, Any]:
    """Compare metadata only: no candidate imports or dependency code execution."""
    root = preflight.CANDIDATE
    result: dict[str, Any] = {"inventory_matches": False, "count": None,
                              "builtin_plugin_count": None, "unexpected_entrypoints": True}
    try:
        raw = (root / "reports/resolved-requirements.txt").read_bytes()
        if hashlib.sha256(raw).hexdigest() != INVENTORY_SHA256:
            return result
        expected: dict[str, str] = {}
        for line in raw.decode("utf-8").splitlines():
            if "==" in line:
                name, version = line.split("==", 1)
                key = _norm(name)
                if key in expected:
                    return result
                expected[key] = version
            elif line.startswith("cli-agent-orchestrator @ file://"):
                expected["cli-agent-orchestrator"] = "2.5.4"
            else:
                return result
        site = root / "venv/lib/python3.13/site-packages"
        if site.resolve(strict=True) != site:
            return result
        actual: dict[str, str] = {}
        plugins: set[str] = set()
        extra = False
        for dist in distributions(path=[str(site)]):
            distribution_name = dist.metadata.get("Name")
            if not distribution_name:
                return result
            key = _norm(distribution_name)
            if key in actual:
                return result
            actual[key] = dist.version
            for entry in dist.entry_points:
                if entry.group == "cao.plugins":
                    if key != "cli-agent-orchestrator" or entry.name in plugins:
                        extra = True
                    plugins.add(entry.name)
                if entry.group == "cao.deciders" and (
                    key != "cli-agent-orchestrator" or entry.name != "fixed_table"
                ):
                    extra = True
        result["count"] = len(actual)
        result["inventory_matches"] = actual == expected
        result["builtin_plugin_count"] = len(plugins)
        result["unexpected_entrypoints"] = extra or plugins != BUILTIN_PLUGINS
    except (OSError, UnicodeError, ValueError, TypeError):
        return result
    return result


def identity() -> dict[str, Any]:
    """Compare pinned CAO package and metadata without running candidate Python."""
    result: dict[str, Any] = {
        "expected_revision": preflight.REVISION,
        "expected_wheel_sha256": preflight.WHEEL_HASH,
        "package_identity": "blocked", "source_origin": "unverified",
        "server_wrapper": "unverified", "dependency_inventory": "unverified",
        "dependency_artifact_integrity": "unverified", "dependency_security_review": "unverified",
        "python_binary_integrity": "unverified", "startup_event_plugins": "unverified",
        "venv_startup_hooks": "unverified", "system_startup_hooks": "unverified",
        "system_sitecustomize": "unverified",
        "inventory_count": None, "builtin_plugin_count": None, "reason": None,
    }
    error = preflight._candidate_identity()
    if error:
        result["reason"] = error
        return result
    try:
        site = preflight.CANDIDATE / "venv/lib/python3.13/site-packages"
        if (list(site.glob("*.pth")) or list(site.glob("sitecustomize*"))
                or list(site.glob("usercustomize*"))):
            result["venv_startup_hooks"] = "blocked"
            result["reason"] = "candidate_venv_startup_hook_present"
            return result
        result["venv_startup_hooks"] = "verified"
        # A system standard-library startup hook is reachable outside the venv.
        # Presence is not proof it is malicious, nor proof of venv loading.
        hook = Path("/usr/lib/python3.13/sitecustomize.py")
        if hook.exists():
            metadata = hook.stat()
            if metadata.st_uid == 0 and metadata.st_size == 0 and not metadata.st_mode & 0o022:
                result["system_sitecustomize"] = "empty_root_owned"
            else:
                result["system_sitecustomize"] = "present_unreviewed"
                result["system_startup_hooks"] = "blocked"
        if not _additional_wheel_files_match():
            result["reason"] = "candidate_additional_wheel_files_mismatch"
            return result
        result["package_identity"] = "verified"
        proc = subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C",
             str(preflight.CANDIDATE / "source"), "remote", "get-url", "origin"],
            env=preflight.GIT_ENV, text=True, capture_output=True, timeout=15, check=True,
        )
        result["source_origin"] = "verified" if proc.stdout.strip() == ORIGIN else "blocked"
        wrapper = preflight.CANDIDATE / "venv/bin/cao-server"
        if wrapper.resolve(strict=True) != wrapper:
            result["server_wrapper"] = "blocked"
        else:
            result["server_wrapper"] = (
                "verified" if hashlib.sha256(wrapper.read_bytes()).hexdigest() == SERVER_WRAPPER_SHA256
                else "blocked"
            )
        details = inventory()
        result["inventory_count"] = details["count"]
        result["builtin_plugin_count"] = details["builtin_plugin_count"]
        result["dependency_inventory"] = "verified" if details["inventory_matches"] else "blocked"
        result["startup_event_plugins"] = (
            "blocked" if not details["unexpected_entrypoints"] else "unverified"
        )
        if details["unexpected_entrypoints"]:
            result["reason"] = "unexpected_or_unverifiable_entrypoints"
        elif any(result[key] == "blocked" for key in ("source_origin", "server_wrapper",
                                                       "dependency_inventory")):
            result["reason"] = "candidate_identity_or_inventory_mismatch"
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile, KeyError, subprocess.SubprocessError):
        result["reason"] = "candidate_identity_unverifiable"
    return result
