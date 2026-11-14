"""Read-only candidate artifact, dependency and interpreter integrity checks.

Three claims are kept separate: installed-file integrity (local RECORD hashes),
source/artifact provenance (recorded pins, not upstream attestation), and
dependency security review (not performed).
"""
from __future__ import annotations

import base64
import csv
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
EXPECTED_DIST_RECORDS = 118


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


def records() -> dict[str, Any]:
    """Verify every installed file listed with a sha256 RECORD hash.

    RECORD is local metadata: it detects local tampering relative to the
    installer's own record, and is not independent upstream provenance.
    """
    result: dict[str, Any] = {
        "record_files": None, "verified_files": 0, "missing_files": 0,
        "mismatched_files": 0, "unsupported_hash_algorithms": 0,
        "symlinked_packages": 0, "editable_install": None, "matches": False,
    }
    root = preflight.CANDIDATE
    site = root / "venv/lib/python3.13/site-packages"
    try:
        if site.resolve(strict=True) != site:
            return result
        records_found = sorted(site.glob("*.dist-info/RECORD"))
        result["record_files"] = len(records_found)
        if len(records_found) != EXPECTED_DIST_RECORDS:
            return result
        for record in records_found:
            with record.open(encoding="utf-8", newline="") as stream:
                for row in csv.reader(stream):
                    if len(row) < 3:
                        continue
                    relative, digest, _ = row
                    path = site / relative
                    if path.is_symlink() or not (path.exists() or path.is_symlink()):
                        if path.is_symlink():
                            result["symlinked_packages"] += 1
                        else:
                            result["missing_files"] += 1
                        continue
                    if not digest:
                        continue
                    algorithm, _, expected = digest.partition("=")
                    if algorithm != "sha256" or not expected:
                        result["unsupported_hash_algorithms"] += 1
                        continue
                    encoded = base64.urlsafe_b64encode(
                        hashlib.sha256(path.read_bytes()).digest()).rstrip(b"=").decode()
                    result["verified_files"] += 1
                    if encoded != expected:
                        result["mismatched_files"] += 1
        direct_url = next(site.glob("cli_agent_orchestrator-2.5.4.dist-info/direct_url.json"), None)
        result["editable_install"] = bool(
            direct_url is not None and '"dir_info"' in direct_url.read_text(encoding="utf-8")
            and "editable" in direct_url.read_text(encoding="utf-8")
        )
        result["matches"] = (
            result["missing_files"] == 0 and result["mismatched_files"] == 0
            and result["unsupported_hash_algorithms"] == 0
            and result["verified_files"] > 0 and result["symlinked_packages"] == 0
            and result["editable_install"] is False
        )
    except (OSError, UnicodeError, ValueError, csv.Error):
        return result
    return result


def interpreter() -> dict[str, Any]:
    """Inspect the venv configuration and interpreter linkage without executing it."""
    result: dict[str, Any] = {
        "venv_config": "unverified", "interpreter_target": "unverified",
        "interpreter_bytes": "unverified", "stdlib": "unverified",
        "startup_path": "unverified", "sitecustomize": "unverified",
    }
    root = preflight.CANDIDATE
    try:
        python = root / "venv/bin/python"
        expected = Path("/usr/bin/python3.13")
        if python.is_symlink():
            result["interpreter_target"] = (
                "verified" if python.resolve(strict=True) == expected.resolve(strict=True)
                else "blocked"
            )
        else:
            result["interpreter_target"] = "blocked"
        config = (root / "venv/pyvenv.cfg").read_text(encoding="utf-8").splitlines()
        settings: dict[str, str] = {}
        for line in config:
            key, separator, value = line.partition("=")
            if separator:
                settings[key.strip().lower()] = value.strip()
        result["venv_config"] = "verified" if (
            settings.get("include-system-site-packages", "").lower() == "false"
            and settings.get("home") == "/usr/bin"
            and settings.get("implementation") == "CPython"
        ) else "blocked"
        stdlib = Path("/usr/lib/python3.13/os.py")
        result["stdlib"] = "verified" if stdlib.is_file() else "blocked"
        # Interpreter bytes are only pinned locally, never against an upstream build.
        result["interpreter_bytes"] = "unverified"
        hooks: list[tuple[int, int, int]] = []
        for name in ("sitecustomize.py", "usercustomize.py"):
            for base in (Path("/usr/lib/python3.13"), Path("/usr/local/lib/python3.13/dist-packages")):
                candidate = base / name
                if candidate.exists():
                    metadata = candidate.stat()
                    hooks.append((metadata.st_uid, metadata.st_size,
                                  metadata.st_mode & 0o777))
        clean = all(uid == 0 and size == 0 and not mode & 0o022
                    for uid, size, mode in hooks)
        result["sitecustomize"] = "verified" if clean else "blocked"
        # `-S` would skip site processing, but CAO needs venv site-packages.
        result["startup_path"] = "venv_site_with_empty_system_sitecustomize"
    except (OSError, UnicodeError, ValueError, TypeError):
        result["startup_path"] = "blocked"
    return result


def identity() -> dict[str, Any]:
    """Compare pinned CAO package and metadata without running candidate Python."""
    result: dict[str, Any] = {
        "expected_revision": preflight.REVISION,
        "expected_wheel_sha256": preflight.WHEEL_HASH,
        "package_identity": "blocked", "source_origin": "unverified",
        "server_wrapper": "unverified", "dependency_inventory": "unverified",
        "dependency_record_integrity": "unverified", "dependency_artifact_integrity": "unverified",
        "dependency_provenance": "unverified", "dependency_security_review": "unverified",
        "python_binary_integrity": "unverified", "startup_event_plugins": "unverified",
        "venv_startup_hooks": "unverified", "system_startup_hooks": "unverified",
        "system_sitecustomize": "unverified",
        "record_files": None, "verified_files": 0, "inventory_count": None,
        "builtin_plugin_count": None, "interpreter": interpreter(), "reason": None,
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
        hook = Path("/usr/lib/python3.13/sitecustomize.py")
        if hook.exists():
            metadata = hook.stat()
            if metadata.st_uid == 0 and metadata.st_size == 0 and not metadata.st_mode & 0o022:
                result["system_sitecustomize"] = "empty_root_owned"
            else:
                result["system_sitecustomize"] = "present_unreviewed"
            result["system_startup_hooks"] = result["interpreter"]["sitecustomize"]
        if not _additional_wheel_files_match():
            result["reason"] = "candidate_additional_wheel_files_mismatch"
            return result
        result["package_identity"] = "verified"
        proc = subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c",
             "core.hooksPath=/dev/null", "-C", str(preflight.CANDIDATE / "source"),
             "remote", "get-url", "origin"],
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
        records_result = records()
        result["inventory_count"] = details["count"]
        result["builtin_plugin_count"] = details["builtin_plugin_count"]
        result["record_files"] = records_result["record_files"]
        result["verified_files"] = records_result["verified_files"]
        result["dependency_inventory"] = "verified" if details["inventory_matches"] else "blocked"
        result["dependency_record_integrity"] = "verified" if records_result["matches"] else "blocked"
        result["startup_event_plugins"] = (
            "blocked" if not details["unexpected_entrypoints"] else "unverified"
        )
        if details["unexpected_entrypoints"]:
            result["reason"] = "unexpected_or_unverifiable_entrypoints"
        elif any(result[key] == "blocked" for key in ("source_origin", "server_wrapper",
                                                       "dependency_inventory",
                                                       "dependency_record_integrity")):
            result["reason"] = "candidate_identity_or_inventory_mismatch"
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile, KeyError, subprocess.SubprocessError):
        result["reason"] = "candidate_identity_unverifiable"
    return result
