"""Non-launching integration with one pinned candidate CAO installation."""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .controller import MockApproval, evaluate

PROJECT = Path(__file__).resolve().parents[2]
CANDIDATE = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/state/orches-agents/candidate-07a"
REVISION = "f31e6163042f23407c129ddeb9657168878fe31d"
WHEEL_HASH = "4691c0fc7c1351195b03a8b0fe20eb27c378272846e30a06db66a7707538a4be"
GIT_ENV = {"HOME": "/dev/null", "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
           "GIT_OPTIONAL_LOCKS": "0"}
NATIVE_WORKER = {
    "read": "allow", "write": "allow", "edit": "allow", "glob": "allow",
    "grep": "allow", "bash": "allow", "task": "deny", "question": "deny",
    "webfetch": "deny", "websearch": "deny", "codesearch": "deny",
    "skill": "allow", "todowrite": "allow",
}


def _candidate_identity() -> str | None:
    """Validate source revision and wheel-to-installed-package bytes, not dependencies."""
    root = CANDIDATE
    try:
        python = root / "venv/bin/python"
        if (root.resolve(strict=True) != root or not python.is_file()
                or python.resolve(strict=True) != Path("/usr/bin/python3.13").resolve(strict=True)):
            return "candidate_location_invalid"
        venv_cfg = root / "venv/pyvenv.cfg"
        if venv_cfg.resolve(strict=True) != venv_cfg:
            return "candidate_location_invalid"
        settings: dict[str, str] = {}
        for line in venv_cfg.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            key = key.strip().lower()
            if not separator or key in settings:
                return "candidate_installation_mismatch"
            settings[key] = value.strip()
        if (settings.get("include-system-site-packages", "").lower() != "false"
                or settings.get("home") != "/usr/bin"
                or settings.get("implementation") != "CPython"):
            return "candidate_installation_mismatch"
        source = root / "source"
        if source.resolve(strict=True) != source:
            return "candidate_location_invalid"
        command = ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                   "-c", "core.hooksPath=/dev/null", "-C", str(source)]
        head = subprocess.run(command + ["rev-parse", "HEAD"], env=GIT_ENV, capture_output=True,
                              text=True, timeout=15, check=True).stdout.strip()
        if head != REVISION:
            return "candidate_revision_mismatch"
        status = subprocess.run(command + ["status", "--porcelain", "--untracked-files=all"],
                                env=GIT_ENV, capture_output=True, text=True, timeout=30,
                                check=True).stdout
        if status:
            return "candidate_source_modified"
        wheel_dir = root / "xdg-cache/uv"
        if wheel_dir.resolve(strict=True) != wheel_dir:
            return "candidate_location_invalid"
        wheels = list(wheel_dir.rglob("cli_agent_orchestrator-2.5.4-py3-none-any.whl"))
        if len(wheels) != 1 or not wheels[0].resolve().is_relative_to(wheel_dir.resolve()):
            return "candidate_wheel_missing_or_ambiguous"
        wheel = wheels[0]
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != WHEEL_HASH:
            return "candidate_wheel_mismatch"
        site = root / "venv/lib/python3.13/site-packages"
        package = site / "cli_agent_orchestrator"
        if site.resolve(strict=True) != site or package.resolve(strict=True) != package:
            return "candidate_installation_mismatch"
        if (list(site.glob("*.pth")) or (site / "sitecustomize.py").exists()
                or (site / "usercustomize.py").exists()):
            return "candidate_startup_hooks_unverified"
        with zipfile.ZipFile(wheel) as archive:
            members = {name for name in archive.namelist()
                       if name.startswith("cli_agent_orchestrator/") and not name.endswith("/")}
            installed = {str(path.relative_to(site)) for path in package.rglob("*")
                         if path.is_file() and "__pycache__" not in path.parts
                         and not path.name.endswith(".pyc")}
            if not members or members != installed:
                return "candidate_installation_mismatch"
            for name in members:
                path = site / name
                if not path.resolve().is_relative_to(package.resolve()) or path.read_bytes() != archive.read(name):
                    return "candidate_installation_mismatch"
    except (OSError, UnicodeError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError):
        return "candidate_identity_unverifiable"
    return None


def _inspect(role: str, rule: dict[str, Any], *,
             test_plugin_fixture: bool = False) -> dict[str, Any] | None:
    """Run only our inspection helper in an empty project-local environment."""
    tmp_root = PROJECT / "tmp"
    tmp_root.mkdir(mode=0o700, exist_ok=True)
    if tmp_root.is_symlink() or not tmp_root.resolve().is_relative_to(PROJECT):
        return None
    with tempfile.TemporaryDirectory(prefix="cao-preflight-", dir=tmp_root) as directory:
        temp = Path(directory)
        for name in ("home", "config", "data", "cache", "cao", "codex", "tmp"):
            (temp / name).mkdir(mode=0o700)
        env = {
            "HOME": str(temp / "home"), "XDG_CONFIG_HOME": str(temp / "config"),
            "XDG_DATA_HOME": str(temp / "data"), "XDG_CACHE_HOME": str(temp / "cache"),
            "CAO_HOME_DIR": str(temp / "cao"), "CODEX_HOME": str(temp / "codex"),
            "TMPDIR": str(temp / "tmp"), "PATH": "/usr/bin:/bin",
        }
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                    "CAO_HOME_DIR", "CODEX_HOME", "TMPDIR"):
            path = Path(env[key])
            metadata = path.stat()
            if (path.resolve(strict=True) != path or not path.is_relative_to(temp)
                    or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700):
                return None
        try:
            proc = subprocess.run(
                [str(CANDIDATE / "venv/bin/python"), "-I", "-B",
                 "-X", "pycache_prefix=" + str(temp / "pycache"),
                 str(PROJECT / "src/orches_controller/candidate_probe.py")],
                input=json.dumps({"role": role, "rule": rule,
                                  "expected_venv": str(CANDIDATE / "venv"),
                                  "test_plugin_fixture": test_plugin_fixture}), text=True, env=env,
                cwd=str(PROJECT), capture_output=True, timeout=30, check=True,
            )
            output = json.loads(proc.stdout)
            if not isinstance(output, dict) or set(output) != {
                "profile_matches", "command_matches", "declared_mcp",
                "managed_path_matches", "native_permissions", "generation_probe_matches",
            }:
                return None
            return output
        except (OSError, ValueError, subprocess.SubprocessError):
            return None


def _redact(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def preflight(manifest: Any, policy: Any, approval: MockApproval | None = None) -> dict[str, Any]:
    """Inspect the candidate only after admission. No result authorizes execution."""
    admission = evaluate(manifest, policy, approval)
    accepted = admission["decision"] == "accepted_dry_run"
    result: dict[str, Any] = {
        "admission": admission,
        "admission_valid": accepted,
        "candidate_contract_verified": False,
        "configuration_verified": False,
        "security_preflight_passed": False,
        "runtime_allowed": False,
        "preview": None,
        "blockers": [],
    }
    if not accepted:
        result["blockers"] = ["admission_rejected"]
        return result
    role = manifest["role"]
    rule = policy["roles"][role]
    result["preview"] = {
        "task_id": _redact(manifest["task_id"]),
        "approved_plan_ref": _redact(manifest["approved_plan_ref"]),
        "target_repository": _redact(manifest["target_repository"]),
        "base_revision": manifest["target_base_revision"],
        "review_revision": manifest["review_revision"],
        "role": role, "profile": rule["profile"], "provider": rule["provider"],
        "model": rule["model"], "reasoning": rule["reasoning"],
        "working_directory": "target_repository_unverified",
        "runtime_environment": "dedicated_role_environment_planned_unverified",
        "synthetic_home_xdg_codex_home": "unverified",
        "tool_grants": rule["tool_grants"], "delegation_grants": rule["delegation_grants"],
        "expected_mcp_servers": [], "plugin_policy": "none_expected_effective_unknown",
        "sandbox": "independent_read_only_required" if role != "worker" else "os_isolation_required",
        "quality_gates": [_redact(item) for item in manifest["required_checks"]],
        "approval": "mock_only", "runtime_readiness": "blocked",
        "command": "unverified",
        "sanitized_command_core": None,
        "opencode_generation": "unverified",
        "opencode_required_flags": "unverified",
        "opencode_generation_fixture": "not_applicable" if role != "worker" else "unverified",
        "opencode_native_permissions": None,
        "managed_config_path": "unverified",
    }
    blockers = ["no_real_authorization", "no_launch_adapter", "effective_configuration_unverified",
                "mcp_and_plugin_inventory_unverified", "runtime_environment_unverified",
                "os_and_api_isolation_unverified", "revision_and_working_directory_unverified",
                "candidate_dependencies_unverified"]
    if role == "reviewer":
        blockers.extend(["reviewer_codex_home_unverified", "reviewer_authentication_unverified"])
    if role == "worker":
        blockers.extend(["worker_shell_is_not_contained", "opencode_generation_unverified",
                         "native_skill_permission_unreviewed"])
    identity_error = _candidate_identity()
    if identity_error:
        blockers.append(identity_error)
    else:
        try:
            inspection = _inspect(role, rule)
        except OSError:
            inspection = None
        if inspection is None:
            blockers.append("candidate_inspection_failed")
        elif (inspection["profile_matches"] is not True or inspection["command_matches"] is not True
              or inspection["declared_mcp"] is not False):
            blockers.append("candidate_profile_or_command_mismatch")
        elif role == "worker" and (
            inspection["managed_path_matches"] is not True
            or inspection["native_permissions"] != NATIVE_WORKER
            or inspection["generation_probe_matches"] is not True
        ):
            blockers.append("candidate_worker_mapping_mismatch")
        else:
            result["candidate_contract_verified"] = True
            result["preview"]["command"] = "candidate_builder_matches_pinned_contract"
            result["preview"]["synthetic_home_xdg_codex_home"] = "isolated_for_probe_only"
            if role == "worker":
                result["preview"]["sanitized_command_core"] = [
                    "opencode", "mini", "--standalone", "--agent", rule["profile"],
                    "--model", rule["model"],
                ]
                result["preview"]["opencode_native_permissions"] = NATIVE_WORKER.copy()
                result["preview"]["managed_config_path"] = "synthetic_home_relative_verified"
                result["preview"]["opencode_generation_fixture"] = "synthetic_v2_and_refusals_passed"
            else:
                result["preview"]["sanitized_command_core"] = [
                    "codex", "--profile", rule["security_profile"], "--model", rule["model"],
                    "-c", "model_reasoning_effort=" + rule["reasoning"],
                    "<other-options-and-instructions-redacted>",
                ]
    result["blockers"] = blockers
    return result
