# TASK 06 — Compatibility and security preflight

**TASK 07A.2 update:** the project now has an offline-only
[controller admission simulation](controller-architecture.md). It does not
perform the migration, validate effective launch-time configuration, authorize
a human, or launch agents. Runtime prerequisites and this plan's no-upgrade
decision remain in force.

**TASK 07A.3 update:** an inspection-only controller adapter checks the pinned
candidate source and installed package and exercises command builders in a
synthetic environment. It does not establish effective Reviewer MCP isolation,
Worker OS isolation, actual runtime paths, or authorization. See
[controller-architecture.md](controller-architecture.md).

**TASK 07B.3 update:** the [controlled runtime assessment](controlled-runtime-integration.md)
checks recorded package bytes and dependency inventory and prepares a
disposable layout, but blocks server startup. Candidate lifespan loads event
plugins and background flows, and the required runtime boundary and complete
dependency/interpreter integrity are not established.

**TASK 07B.3R update:** the candidate server was started once in a private
mount/network/PID namespace with a disposable CAO home; `/health` answered from
that exact process and the owned process group and endpoint were verified shut
down. Startup side effects are inventoried and installed files match RECORD
hashes. Dependency security review, upstream provenance, provider egress,
credentials, Reviewer effective isolation and human approval remain blockers;
no AI execution is authorized.

**Decision: do not upgrade or launch agents yet.** Select upstream commit
[`f31e6163042f23407c129ddeb9657168878fe31d`](https://github.com/awslabs/cli-agent-orchestrator/commit/f31e6163042f23407c129ddeb9657168878fe31d)
as a **candidate for future isolated evaluation**, not an approved production
upgrade. It adds OpenCode v2 support but does not solve this host's config
isolation or establish Reviewer MCP isolation. The Reviewer remains blocked
from live use until unauthorized capabilities are ruled out. The Worker remains
uninstalled. No model, provider, account, or cost policy changed.

## 1. Baseline and confirmed blockers

- CAO 2.5.3, Codex 0.167.0, OpenCode 2.3.0 and tmux 3.7c are installed.
  `CAO_HOME_DIR` remains `~/.local/state/orches-agents/cao`. The doctor reports
  the blocked Worker, v2 mismatch and 9p path. No server or agent was started.
- CAO 2.5.3 launches v1 root flags; OpenCode 2.3.0's `mini --help` advertises
  `--agent`, `--model`, and the global `--standalone` flag. That is a CLI
  interface check, not proof of initialization, inference, or correct response
  extraction.
- CAO 2.5.3 and the candidate both compute
  `OPENCODE_CONFIG_DIR = Path.home() / ".aws" / "opencode"` in
  [`constants.py`](https://github.com/awslabs/cli-agent-orchestrator/blob/f31e6163042f23407c129ddeb9657168878fe31d/src/cli_agent_orchestrator/constants.py).
  Their provider sets `OPENCODE_CONFIG_DIR` and `OPENCODE_CONFIG` at launch.
  An inherited override or `CAO_HOME_DIR` does not relocate that constant.
  On this host the normal `~/.aws` is on 9p, where owner-only modes are not
  effective. An upstream upgrade alone **does not** fix this.
- OpenCode's data/authentication and cache locations are separate from its CAO
  config. Redirecting configuration alone neither isolates nor authorizes
  copying provider authentication.

## 2. Reviewer inheritance audit

The installed Reviewer explicitly lists `fs_read` and `fs_list`, has no
`mcpServers`, and selects `orches_reviewer`; CAO's inspected TASK 05 command
injected no MCP overrides. The built-in reviewer role is broader, so the
explicit allowlist is load-bearing. Codex's CAO tool allowlist is prompt-based.
The prior read-only sandbox probe applied to a **shell command**, not to MCP
servers, hooks, apps, or all provider-hosted tools. A separate TASK 03 probe
showed the Supervisor's MCP process could write and reach localhost outside the
shell sandbox. A sandboxed command's network denial is not total egress denial.
Provider inference itself necessarily needs its separately authorized transport.

Installed `codex --help` documents `--profile` as a layer over the base user
configuration and `-c` as an override. Current
[Codex config documentation](https://developers.openai.com/codex/config-file/config-basic/)
lists, highest first, CLI overrides, trusted project layers, selected profile,
user config, managed defaults, system config and defaults, subject to managed
requirements. This online documentation can evolve; validate semantics against
the installed binary during implementation. CAO can also merge Agent Plugin
MCP servers into an installed launch profile; Codex can discover plugins, apps
and hooks through other configuration. A directory-name-only check found no
non-hidden CAO agent-plugin package directory: the directory was absent.
That does not audit other plugin or Codex sources.

**Offline synthetic check, installed Codex 0.167.0:** a disposable independent
`CODEX_HOME`, containing only a fake `synthetic_probe` stdio server, reported:

| Layer | `codex mcp list --json` result |
| --- | --- |
| Base | `synthetic_probe`, enabled |
| `mcp_servers = {}` profile | `synthetic_probe`, enabled |
| Profile with `[mcp_servers.synthetic_probe]` and `enabled = false` | `synthetic_probe`, disabled |

No server was launched. This demonstrates merging and a supported per-known-name
disable in this synthetic configuration, not a wildcard deny or proof of model
tool visibility. Re-run precedence checks for trusted-project and CAO-injected
overrides: a later override or an unknown new server can defeat an enumerated
deny. The CLI's MCP diagnostic may output server commands, environment values,
headers, URLs or other sensitive material. **The actual user's effective
server list and plugin catalog were not inspected**, to avoid reading or
printing possible secrets; no server names or capabilities are asserted for
that configuration. Model-visible tools and actual Reviewer delegation remain
unverified. Do not run diagnostic commands that expose those values in logs.

**Isolation options:** (1) individually disable every known server using the
supported `enabled = false`, and separately disable/audit apps, plugins, hooks
and subagents, but fail closed on any new or unrecognized source; this is not
inherently deny-by-default. (2) Prefer a dedicated, owner-only `CODEX_HOME`
with a project-owned minimal config and named Reviewer layer, plus controlled
trusted-project, managed-policy, CAO plugin and launch-override inputs. Do not
copy or symlink authentication in this task. Authentication provisioning and
per-Reviewer environment delivery need explicit authorization and verification.
(3) A managed allowlist or outer OS/container policy may provide a stronger
boundary if actually supported and verified for this version; its deployment
and protection from less-restricted overrides are unresolved.

Before a live Reviewer is permitted, an operator must use a secret-safe method
to audit the **effective** server/plugin/app/hook inventory and CAO-generated
overrides for the exact launch, reject unknown entries, verify any managed
requirements and higher-priority project config, and use a controlled
non-destructive canary to verify no unauthorized tools/processes are available.
Separate no-inference config diagnostics from a later explicitly authorized
model-turn test. The required per-agent delivery and hard fail-closed guard do
not yet exist; a clean profile or empty map alone is insufficient.

## 3. Upstream v2 changes and evidence

[PR #1173](https://github.com/awslabs/cli-agent-orchestrator/pull/1173)
merged as `f31e6163042f23407c129ddeb9657168878fe31d` on 2026-11-03.
Its `detect_opencode_major` probes `opencode --version` and either root or
`mini --help`, checks major 1 or 2 and required flags, and fails on unknown
versions, failed probes or missing flags. V2 builds
`opencode mini --standalone --agent <profile> --model <model>`; standalone is
necessary to avoid reusing a background service with another terminal's
environment. The server's probe PATH and tmux worker shell's PATH must resolve
the same binary. A UI overlay preserves footer/turn summaries without
auto-approving permissions. First-run plugin setup may need network and time;
that is not authorized by this preflight.

The candidate implements v2 `ctrl+p menu` readiness, `esc interrupt`/`esc stop`
processing, permission prompts, completion summary parsing, CLI-exit checks,
persisted generation and bounded scrollback extraction. Extraction rejects
unverifiable prompt/response boundaries rather than returning a transcript as an
answer. Narrow panes, altered keybindings, truncated scrollback, restart and
missing prompt state are hazards requiring testing. See the
[provider](https://github.com/awslabs/cli-agent-orchestrator/blob/f31e6163042f23407c129ddeb9657168878fe31d/src/cli_agent_orchestrator/providers/opencode_cli.py)
and [v2 unit tests](https://github.com/awslabs/cli-agent-orchestrator/blob/f31e6163042f23407c129ddeb9657168878fe31d/test/providers/test_opencode_cli_v2.py).
Those tests cover mocked generation probes, missing flags, synthetic model
arguments, v2 states, extraction and failure boundaries; they do not specifically
test this project's `#max` pin. The candidate source appends the model as a
single argument, so it can carry the pin in principle; its exact
`opencode/deepseek-v4.1-flash-free#max` command and runtime interpretation need
candidate-side regression tests. Do not infer model availability from a catalog.

PR #1173 reports 151 passing tests and a live Codex/OpenCode v2.2.3 handoff;
its [live e2e test](https://github.com/awslabs/cli-agent-orchestrator/blob/f31e6163042f23407c129ddeb9657168878fe31d/test/e2e/test_opencode_v2_delegation.py)
uses authenticated providers, Worker MCP delegation and a write. It is **not**
a test of this project's policy and must not be run unchanged. GitHub reports
successful unit checks on Python 3.11/3.12 and security checks on the candidate;
dependency review was skipped. This preflight did not run upstream tests and
does not claim 2.3.0 end-to-end compatibility.

GitHub's tag API lists v2.5.4 (`bfad0d4b3b793b202236152412efde4dca119f0d`)
as the newest tag examined; its provider, like v2.5.3, lacks the v2 launch
branch. PyPI reports 2.5.4 as latest. Candidate `pyproject.toml` still says
`2.5.4`, so a version string alone cannot distinguish it from the published
release. Verify provenance by full commit and artifact hash. This candidate is
[158 commits ahead of v2.5.3](https://github.com/awslabs/cli-agent-orchestrator/compare/v2.5.3...f31e6163042f23407c129ddeb9657168878fe31d),
including Codex startup/exit handling and profile resolution, MCP authorization,
local bearer handling and terminal identity. Its schema adds `delegateTools`;
existing 2.5.3 documentation and assumptions cannot simply be applied to it.
The comparison API's changed-file list is capped at 300; this is a targeted
risk review, **not a complete diff audit**, especially for worktrees, tmux,
authentication, profile loading and plugin behavior. Complete that audit in
the isolated evaluation. The candidate declares Python `>=3.11`; local 3.13
fits the stated range, but dependencies and platform-specific build artifacts
have not been resolved or tested here.

## 4. Runtime isolation alternatives

| Option | Assessment |
| --- | --- |
| A. Official override | No CAO-managed OpenCode-root override in the candidate's constants/provider source. OpenCode's own environment options do not override the path CAO writes and passes. Request an upstream-supported override if needed; do not patch or fork. |
| B. Dedicated HOME/XDG | Most direct **candidate**: start the whole isolated CAO runtime with a dedicated ext4 HOME so `HOME/.aws/opencode` is ext4, and explicitly pin `CAO_HOME_DIR`. Isolate XDG config/data/cache as well. Verify `CODEX_HOME` and named profiles, authentication, model config, executable PATH, tmux server environment, and all MCP child inheritance. Sharing the normal Codex home preserves profiles but also inherits its MCP and credentials; a separate home needs an approved authentication mechanism. A process environment is not a sandbox, and per-role env delivery is not yet proven. |
| C. Indirection | A symlink below the existing `~/.aws` changes unrelated user-visible AWS state and may have 9p/Windows portability and target-permission implications; a bind mount may require privileges or a user/mount namespace and lifecycle management. Neither contains a shell-capable Worker. Not approved or implemented. |
| D. Container | Can provide distinct home, UID, mounts and network controls, but requires a reviewed image, credential provisioning, workspace mounts, tmux/CAO access and authenticated communication. Loopback inside a container is not host loopback; exposing the unauthenticated API is unsafe. More operational complexity, but may be necessary for strong worker containment or parallel isolation. No integration has been proven. |

**Recommendation:** evaluate B first, in an isolated side-by-side runtime, with
separate minimal Reviewer Codex configuration and an operator-chosen secure
authentication mechanism. Prefer a future official root override over HOME
indirection if one is released. The exact preferred path
`~/.local/state/orches-agents/opencode` is not natively selectable by this
candidate; a dedicated HOME yields its own `.aws/opencode` below that HOME.
No currently verified supported option satisfies **all** requirements, including
existing Codex profile preservation, deny-by-default Reviewer MCP, and safe
parallel Workers. An operator decision and the tests below are prerequisites.
Worktree or HOME separation alone is not a security boundary for Worker shell
access.

## 5. Staged upgrade and rollback proposal — not executed

1. Obtain explicit approval for source evaluation, isolated local writes,
   dependencies and later any runtime/authentication actions. Keep CAO 2.5.3,
   its executable paths, running state, profiles and pinned home unchanged.
   Do not run `cao update`.
2. Fetch the official repository at the **full candidate SHA** above into an
   approved isolated directory. Verify origin, `git rev-parse HEAD`, signed
   commit/provenance where verifiable, and review the commit plus full diff from
   the 2.5.3 release source. Compare the installed distribution with the 2.5.3
   release artifact rather than assuming its bytes equal the Git tag. GitHub
   marks the candidate commit signature verified; independently verify locally.
   Record hashes of any downloaded or locally built artifacts.
3. Review dependency and lockfile changes, Python 3.13 compatibility, Rust/TUI
   build requirements and the candidate's still-`2.5.4` metadata. Build/install
   into a **separate venv**, not `uv tool upgrade` or the existing uv tool.
   Pin resolved dependency hashes and use explicit venv executable paths.
   Offline deterministic tests are preferable; dependency downloads require
   separate authorization. Stop on missing artifacts or provenance ambiguity.
4. Before any trial that writes runtime state, stop only operator-authorized
   processes, confirm no other server uses the active home, and arrange an
   operator-approved owner-only backup of only necessary non-secret project
   profiles/configuration and database state. Do not read/copy `.env`, auth,
   tokens, or logs. Record version and hashes of existing named layers and
   store profiles. Do not let candidate migrations touch the active database.
5. Run candidate tests with a disposable, owner-only ext4 HOME, separate
   `CAO_HOME_DIR`, XDG roots, temporary repo and tmux socket. Never run a second
   CAO home concurrently under the project's normal runtime; any side-by-side
   server test needs an explicit isolation exception and distinct socket/port,
   localhost only. Mock/provider-free fixture tests should use no server where
   possible. Verify that no 9p path is read or written, no existing profile is
   overwritten, and no personal provider config/auth is inherited.
6. Inspect generation detection and the built command against the real installed
   version/help without launching Mini. Assert exact free `#max` model argument,
   no fallback, separate standalone process, effective managed path, profile
   and permissions. Test a mismatched PATH and missing flags fail closed.
7. Run offline fixtures for v1/v2 readiness, processing, dialogs, errors, stale
   footer, completion, response boundaries, narrow panes, multiline prompts,
   restart/recovery and truncation. Test worktree cleanup, multiple Workers'
   separate state and MCP environment inheritance with synthetic processes, not
   provider sessions. Include CAO MCP grants, plugins and all new `delegateTools`
   defaults and ensure no privilege broadening.
8. Validate Supervisor, Planner and Reviewer profiles/layers and candidate
   launch builders: expected profile, model, effort, no bypass, exact
   allowlists, and no unintended MCP/plugin injection. Inspect the effective
   Reviewer configuration through a secret-safe, fail-closed method. Test
   read/write/network restrictions separately from MCP tool availability.
9. Require operator review of all results and a separate approval for switching
   to the candidate; do not select it by a mutable branch or by its ambiguous
   `2.5.4` version. A real provider initialization, real model turn, paid use,
   authenticated handoff, and parallel orchestration each require explicit
   authorization and a cost/security review. Test readiness, completion,
   extraction and permissions in the exact environment before operational use.
   Rate limits stop the run; never use a paid fallback or alternate account.

**Rollback:** Until promotion, stop only candidate-owned processes, keep the
original CAO 2.5.3 installation and active home intact, and remove only reviewed
disposable candidate artifacts with operator authorization. If promotion is
later approved, preserve the prior venv/executable selection and a verified,
consistent non-secret runtime backup before switching. On failure stop the
candidate, restore the previous executable selection and pinned configuration,
and restore project runtime state only from a reviewed compatible backup if a
migration actually modified it; never downgrade a migrated database in place.
Re-run version, profile, sandbox and doctor checks. Do not delete unmerged
worktrees, touch unrelated tmux processes, or roll back credentials.

## 6. Operator decisions and exit gates

- Approve or reject the isolated HOME/XDG design, paths, tmux environment,
  parallel-worker isolation and any stronger OS boundary.
- Decide how a separate Reviewer `CODEX_HOME` receives authorized
  authentication without copying or exposing credentials; decide how to
  enforce per-role environment and audit managed/project/plugin sources.
- Approve the candidate SHA and dependency/source review, or wait for a tagged
  release that contains the fix. No upgrade is authorized by this document.
- Approve network/package acquisition, non-secret backup scope, and any
  temporary candidate test resources separately.
- Explicitly approve any live provider or model operation and potential cost.
  Until then, Reviewer live use and Worker installation remain blocked.
