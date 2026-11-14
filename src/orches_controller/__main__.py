"""Offline validation CLI. No execution or real approval options exist."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .controller import evaluate, load_json, mock_approval
from .preflight import preflight


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline admission simulation; never launches agents.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--mock-approval", action="store_true",
                        help="simulate approval of this exact manifest for dry-run only")
    parser.add_argument("--preflight", action="store_true",
                        help="inspect the pinned candidate without launching; blocked results exit 1")
    args = parser.parse_args()
    policy_path = Path(__file__).resolve().parents[2] / "config" / "agent-policy.json"
    try:
        manifest = load_json(args.manifest.read_text(encoding="utf-8"))
        policy = load_json(policy_path.read_text(encoding="utf-8"))
        approval = None
        if (args.mock_approval and isinstance(manifest, dict)
                and isinstance(manifest.get("target_base_revision"), str)):
            approval = mock_approval(manifest, policy, manifest["target_base_revision"])
        result = preflight(manifest, policy, approval) if args.preflight else evaluate(
            manifest, policy, approval
        )
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
        result = {"decision": "rejected", "runtime_allowed": False,
                  "reasons": ["input_unreadable_or_invalid"],
                  "plan": {"mode": "dry_run_only", "adapter": None,
                           "role": None, "profile": None, "provider": None,
                           "model": None, "reasoning": None, "security_profile": None,
                           "effective_configuration_verified": False,
                           "runtime_blockers": ["no_execution_adapter", "no_real_authorization",
                                                "effective_configuration_unverified"]},
                  "audit": {"manifest_sha256": None, "policy_sha256": None,
                            "authorization": "none"}}
        if args.preflight:
            result = {"admission": result, "admission_valid": False,
                      "candidate_contract_verified": False, "configuration_verified": False,
                      "security_preflight_passed": False, "runtime_allowed": False,
                      "preview": None, "blockers": ["input_unreadable_or_invalid"]}
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    if args.preflight:
        # An inspected command is not a verified security boundary.
        return 0 if result.get("security_preflight_passed") is True else 1
    return 0 if result["decision"] == "accepted_dry_run" else 1


if __name__ == "__main__":
    raise SystemExit(main())
