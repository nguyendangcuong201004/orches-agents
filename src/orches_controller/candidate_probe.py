"""Candidate-venv child process: inspect builders, never execute their output.

This file is run only after the parent verifies the pinned candidate artifacts.
It emits booleans and a fixed native-permission summary, never raw commands,
profile content, exception text, environment values, or plugin configuration.
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import cli_agent_orchestrator  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.agent_plugins.mcp_delivery import McpDeliveryResult  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.constants import OPENCODE_CONFIG_DIR  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.providers.codex import CodexProvider  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.providers.opencode_cli import OpenCodeCliProvider  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.utils.agent_profiles import (  # type: ignore[import-not-found,import-untyped]
    ProfileSource,
    parse_agent_profile_text,
)
from cli_agent_orchestrator.utils.delegation import resolve_delegate_tools  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.utils.opencode_cli import detect_opencode_major  # type: ignore[import-not-found,import-untyped]
from cli_agent_orchestrator.utils.opencode_permissions import (  # type: ignore[import-not-found,import-untyped]
    cao_tools_to_opencode_permission,
)
from cli_agent_orchestrator.utils.tool_mapping import resolve_allowed_tools  # type: ignore[import-not-found,import-untyped]


def main() -> None:
    data = json.load(sys.stdin)
    expected_venv = Path(data["expected_venv"]).resolve(strict=True)
    if (Path(sys.prefix).resolve() != expected_venv
            or not Path(cli_agent_orchestrator.__file__).resolve().is_relative_to(expected_venv)):
        raise RuntimeError("candidate import path mismatch")
    root = Path(__file__).resolve().parents[2]
    role = data["role"]
    files = {
        "supervisor": root / "config/supervisor-controller-candidate.md",
        "planner": root / "profiles/planner.md",
        "worker": root / "profiles/worker.md",
        "reviewer": root / "profiles/reviewer.md",
    }
    rule = data["rule"]
    profile = parse_agent_profile_text(files[role].read_text(encoding="utf-8"), rule["profile"])
    declared_mcp = bool(profile.mcpServers)
    grants = resolve_allowed_tools(profile.allowedTools, profile.role, list(profile.mcpServers or {}))
    ceiling = resolve_delegate_tools(profile.delegateTools, profile.role, grants)
    expected_role = {"supervisor": "supervisor", "planner": "planner",
                     "worker": "developer", "reviewer": "reviewer"}[role]
    profile_ok = (
        profile.name == rule["profile"] and profile.role == expected_role
        and profile.provider == rule["provider"] and profile.model == rule["model"]
        and profile.codexProfile == rule["security_profile"]
        and set(grants) == set(rule["tool_grants"])
        and set(ceiling) == set(rule["delegation_grants"])
        and "*" not in grants and "*" not in ceiling and not declared_mcp
        and (profile.codexConfig or {}) == (
            {} if role == "worker" else {"model_reasoning_effort": rule["reasoning"]}
        )
    )
    result = {"profile_matches": bool(profile_ok), "command_matches": False,
              "declared_mcp": declared_mcp, "managed_path_matches": None,
              "native_permissions": None, "generation_probe_matches": None}
    # Never feed an unauthorized profile into a provider command builder.
    if not profile_ok:
        print(json.dumps(result, sort_keys=True))
        return
    if role == "worker":
        provider = OpenCodeCliProvider("preflight", "preflight", "preflight",
                                       agent_profile=profile.name, model=profile.model)
        # Inspect the v2 branch without starting Mini or claiming detection.
        provider._cli_major = 2
        parts = shlex.split(provider._build_launch_command())
        index = parts.index("opencode")
        result["command_matches"] = parts[index:] == [
            "opencode", "mini", "--standalone", "--agent", "worker",
            "--model", "opencode/deepseek-v4.1-flash-free#max",
        ]
        result["managed_path_matches"] = OPENCODE_CONFIG_DIR == Path.home() / ".aws/opencode"
        result["native_permissions"] = cao_tools_to_opencode_permission(grants)
        def reply(text: str) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess([], 0, stdout=text, stderr="")
        target = "cli_agent_orchestrator.utils.opencode_cli.subprocess.run"
        with patch(target, side_effect=[reply("opencode v2.3.0"), reply(
            "--agent --model --standalone "
        )]):
            major = detect_opencode_major()
        failures = 0
        for replies in ([reply("3.0.0")], [reply("2.3.0"), reply("--agent --model ")]):
            with patch(target, side_effect=replies):
                try:
                    detect_opencode_major()
                except RuntimeError:
                    failures += 1
        result["generation_probe_matches"] = major == 2 and failures == 2
    else:
        provider = CodexProvider("preflight", "preflight", "preflight",
                                 agent_profile=profile.name, allowed_tools=grants)
        synthetic = McpDeliveryResult(
            servers={"fixture": {"command": "true", "args": []}},
            owners={"fixture": "synthetic_fixture"},
        )
        plugin_patch = (
            patch("cli_agent_orchestrator.agent_plugins.mcp_delivery.collect_plugin_mcp_servers",
                  return_value=synthetic) if data.get("test_plugin_fixture") is True
            else nullcontext()
        )
        with patch("cli_agent_orchestrator.providers.codex.agent_profiles.load_launch_profile",
                   return_value=(profile, ProfileSource.INSTALLED)), plugin_patch:
            parts = shlex.split(provider._build_codex_command())
        prefix = ["codex", "--profile", rule["security_profile"], "--no-alt-screen",
                  "--disable", "shell_snapshot", "--model", rule["model"], "-c",
                  'model_reasoning_effort="' + rule["reasoning"] + '"', "-c",
                  "check_for_update_on_startup=false", "-c"]
        result["command_matches"] = (
            parts[:len(prefix)] == prefix and len(parts) == len(prefix) + 1
            and parts[-1].startswith("developer_instructions=$(cat ")
            and parts[-1].endswith(")")
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        # Candidate command builders are inspection-only here. Even an unexpected
        # code path must not spawn a provider, server, or MCP subprocess.
        with patch("subprocess.Popen", side_effect=RuntimeError("subprocess disabled")):
            main()
    except Exception:  # noqa: BLE001 - never emit potentially sensitive candidate exceptions
        # Errors may contain profile contents, paths, environment or secrets.
        print('{"probe_error":true}')
        sys.exit(1)
