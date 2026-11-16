# AGENTS.md

Repository-level instructions for AI coding agents working on `orches-agents`.
These rules apply to every agent, regardless of provider (Claude Code, Codex,
OpenCode, or a CAO supervisor/worker).

## Read first

1. Read this file and the relevant document under `docs/`.
2. Inspect `git status` and existing files before editing.
3. Run `bash scripts/doctor.sh` when the task depends on the local toolchain.
4. Treat the files in this repository as user work. Never delete or overwrite
   unrelated changes.

## Non-negotiable rules

1. **Do not fork or reimplement CAO.** Use documented CAO sessions, profiles,
   delegation tools, and worktree support. Do not modify CAO's engine or vendor
   its source into this repository.
2. **No secrets.** Do not read, print, copy, or commit API keys, tokens,
   credential files, `.env` files, shell history, or provider auth stores. Do
   not dump environment variables. If a task seems to require a secret, stop
   and ask the operator to configure it outside the repository.
3. **No automatic cloud provisioning.** Do not create cloud resources, connect
   accounts, change billing, or launch paid AI tasks without explicit operator
   approval.
4. **No unrestricted agents.** Do not use `--yolo`, `allowedTools: ["*"]`, or
   equivalent bypasses unless the operator explicitly requests it for a
   specific, isolated task. Prefer least-privilege roles and allowlists.
5. **No automatic merges.** Do not merge pull requests or push to protected
   branches. Pull-request creation and merge approval are separate, explicit
   steps.
6. **Do not commit, push, or open a pull request unless the operator asks.**
   Phase 01 is repository initialization only. When commits are requested, use
   a focused message and never commit generated runtime state.
7. **Stay inside the project for writes.** Read-only environment inspection
   outside the project is allowed. Do not modify global tool installations,
   system Python, shell startup files, or provider configuration unless the
   task explicitly authorizes it.
8. **Do not invent CLI flags or schemas.** Verify against the installed
   `--help`, the official CAO documentation, or CAO source. If documentation is
   unavailable, record the limitation instead of guessing.
9. **Keep documentation accurate.** If behavior, prerequisites, or architecture
   changes, update the affected document in the same change.
10. **Use English** for code, comments, documentation, commit messages, and
    pull-request descriptions.

## Current phase boundary

Phase 02 installed and validated the local orchestration runtime:

- CAO **2.5.3**, pinned in an isolated uv tool environment on Python 3.13
- tmux **3.7c** at `~/.local/bin/tmux`, with Ubuntu's `/usr/bin/tmux` 3.2a
  preserved
- system `python3` 3.10.12 left unchanged
- `cao-server` verified on `127.0.0.1:9889`; the server was stopped after the
  test

TASK 03 configured and validated the first two agent profiles:

- Codex **Supervisor** (`profiles/supervisor.md`) with `@cao-mcp-server`,
  `fs_read`, and `fs_list`;
- Codex **Planner** (`profiles/planner.md`) with `fs_read` and `fs_list` only,
  and no `mcpServers`;
- both use named Codex layers (`profiles/codex/*.config.toml`) with
  `sandbox_mode = "read-only"` and `approval_policy = "never"`;
- CAO's home is pinned to `~/.local/state/orches-agents/cao` (ext4, `0700`).

TASK 04 configured the OpenCode Worker but deliberately did not install it:

- **Worker** (`profiles/worker.md`), provider `opencode_cli`, model
  `opencode/deepseek-v4.1-flash-free#max` (free tier, `max` variant),
  `allowedTools: fs_*, execute_bash`, and **no** `@cao-mcp-server`;
- it validates with the installed CAO, and its launch command was inspected
  without starting a session;
- it is **not installed**, and both blockers are upstream limitations recorded
  in `docs/model-routing.md` §5: CAO 2.5.3 hardcodes OpenCode's config root to
  `~/.aws/opencode` (a 9p Windows mount that cannot hold POSIX modes), and it
  launches OpenCode v1 flags that the installed v2.3.0 CLI rejects.

TASK 05 configured and installed the independent Codex **Reviewer**
(`profiles/reviewer.md`) with `fs_read`, `fs_list`, no declared MCP server,
`orches_reviewer`, and explicit `gpt-6.1-terra`/`xhigh` routing. Its shell
sandbox was tested without inference. The built command injects no MCP server,
but inherited Codex or plugin configuration can still supply one; do not claim
the complete runtime has no MCP access or automatic network access until that
boundary is independently verified. Do not launch the Reviewer until
unauthorized capabilities are ruled out. See `docs/review-contract.md` and
`docs/compatibility-remediation-plan.md`.

Do not install the Worker profile, and do not work around either blocker without
an explicit operator decision. Do not create orchestration workflows or gate
scripts without an explicit new task. Do not launch an agent session without
explicit authorization. TASK 06 is a preflight only; its candidate CAO commit
is not approved or installed. The recommended next task is **TASK 07 — Implement
Approved Compatibility Remediation**, only after explicit operator decisions.

## Trusted-local personal workflow boundary

A separate personal workflow lives in `src/orches_controller/personal.py` and
`scripts/personal.sh`. It is **not** CAO and does not modify CAO, its profiles,
or its home. It invokes the installed Codex and OpenCode CLIs directly for one
operator and requires a typed confirmation before every real model stage.

- Use `scripts/personal.sh demo` and the focused tests for deterministic
  verification. They use mock providers and make no model request.
- Do not run real manual `plan`, `approve`, `implement`, or `review` stages
  without explicit operator authorization and an interactive terminal. The
  separate `autonomous` mode is authorized by its deliberate scoped invocation;
  do not run it with real providers during implementation or verification without
  explicit operator authorization.
- Do not use it against `orches-agents` itself; the controller refuses that
  repository.
- Worker shell access is denied by default. `--allow-worker-shell` is not a
  sandbox and requires the separate `allow-shell` confirmation. Do not enable it
  as a convenience.
- The manual controller must not commit, push, merge, or create a pull request.
  Autonomous runs may commit and publish only when the operator explicitly
  authorizes feature-branch PR publication at run creation; never merge.
- Autonomous mode does not use manual approval tokens and uses only explicitly
  configured trusted-local validation commands. Test execution is not a
  security sandbox. Do not use real publishing during implementation or tests.
  See `docs/personal-workflow.md`.
- Run artifacts default to `~/.local/state/orches-agents/personal-runs` and must
  stay outside the target and controller repositories.
- The pinned routing is `gpt-6.1-terra`/`xhigh` for Planner and Reviewer and
  `opencode/deepseek-v4.1-flash-free#max` for the Worker, with no fallback.
- A Git worktree bounds accidental changes, not access. The Worker and the Codex
  stages run with the operator's OS authority; inherited Codex MCP/plugin
  configuration and machine-wide OpenCode configuration are not proven absent.
- See [docs/personal-workflow.md](docs/personal-workflow.md) for commands,
  artifacts, compatibility notes, and limitations.

Operational boundaries for the installed runtime:

- Do not run `cao update`. The version is pinned; upgrades require an explicit,
  reviewed task.
- Route every CAO command through `scripts/cao-env.sh` (for example
  `scripts/cao-env.sh cao profile list`) so it resolves the pinned
  `CAO_HOME_DIR`. Do not let two CAO homes be in use at once.
- Start `cao-server` with `--host 127.0.0.1 --port 9889`. Never bind it to
  `0.0.0.0` or expose it through a tunnel without authentication.
- Stop only the server process started for the current task; never kill
  unrelated `cao-server` or tmux processes.
- Do not launch provider agents, create sessions, authenticate providers, or
  make paid model requests without explicit operator authorization.
- Do not modify `~/.codex/config.toml` or `~/.aws`. The project's Codex settings
  live in separate `~/.codex/<name>.config.toml` layers, installed by
  `bash scripts/cao-env.sh codex-install`.
- Do not change which model an agent uses as part of another task. Model
  selection is routing configuration, recorded in
  `docs/model-routing.md`, not a code fix.

## Working conventions

- Prefer small, reviewable changes over broad scaffolds.
- Keep shell scripts compatible with Bash on WSL2 and avoid new dependencies.
- Use `#!/usr/bin/env bash` and `set -u`; use `set -euo pipefail` only when the
  script's error handling is designed for it.
- Keep provider-specific logic in profiles or clearly named adapters. Do not
  leak provider flags into provider-neutral orchestration code.
- Use `main` as the default branch. Work on a feature branch when a task involves
  code changes; use a Git worktree when parallel agents may edit the repository.
- Do not add generated lockfiles, caches, logs, or local state to Git.

## CAO-specific guidance

- Agent profiles are Markdown with YAML frontmatter. `name` and `description`
  are required. Set `provider`, `role`, `allowedTools`, `codexProfile`, and
  `codexConfig` deliberately. CAO 2.5.3 rejects an unknown key such as
  `delegateTools`; express the delegation ceiling with `allowedTools` and the
  set of installed profiles.
- `role: supervisor` is for orchestration. Built-in roles are `developer`,
  `reviewer`, `supervisor`, and `workflow_scout`. A custom role such as
  `planner` must be defined in `settings.json`; the project maps it to
  `["fs_read", "fs_list"]`. Do not reuse `role: reviewer` for the Planner: its
  default grant includes `@cao-mcp-server`.
- Worker profiles must not exceed the supervisor's delegation ceiling.
- The OpenCode provider is experimental in CAO. Verify the installed CAO
  version and OpenCode CLI generation before relying on it. CAO 2.5.3 launches
  OpenCode **v1** flags (`--agent`, `--model`); OpenCode v2 requires
  `mini --standalone --agent … --model …`. Check `opencode --version` and
  `opencode mini --help` before assuming a launch will work.
- OpenCode's `allowedTools` vocabulary is derived from `ROLE_TOOL_DEFAULTS`. It
  recognizes `fs_*` but **not** the narrower `fs_write`; listing `fs_write`
  warns while translating to the same permission set. Use `fs_*` plus the
  specific categories you need.
- In CAO 2.5.3 the MCP grant is per **server**, not per tool. Adding
  `@cao-mcp-server` also authorizes `assign`, `handoff`, `assign_elastic`,
  `workflow_run`, `workflow_resume`, and `workflow_start`. A Worker must not
  list it, or it can mint terminals under another profile and bypass the
  Supervisor's approval gate. Use blocking `handoff` for Worker reporting.
- OpenCode has no sandbox equivalent to Codex's `sandbox_mode`. A Worker with
  `execute_bash` can read any file the operator can read and reach the network.
  Worktree isolation prevents accidental overlap, not access. Do not describe a
  Worker as contained.
- Never configure a fallback model for the Worker. A rate-limited or unavailable
  free model must stop the task, not degrade to a paid one.
- Codex tool allowlists are prompt-based. The real control is a named
  `codexProfile` pointing at `$CODEX_HOME/<name>.config.toml` with
  `sandbox_mode = "read-only"` and `approval_policy = "never"`. Never place
  `"*"` in `allowedTools`: CAO then launches `codex --yolo` and discards the
  profile, logging only a warning.
- Do not use the legacy `[profiles.<name>]` table form in
  `~/.codex/config.toml`; Codex 0.167.0 rejects `--profile` when it is present.
- CAO's HTTP API is local and, by default, unauthenticated. Never expose it to
  a network interface.
- CAO's home is `~/.local/state/orches-agents/cao`, pinned by
  `CAO_HOME_DIR` in `scripts/cao-env.sh` (ext4, mode `0700`). CAO's default
  home `~/.aws/cli-agent-orchestrator` resolves through the `~/.aws` symlink to
  the Windows 9p filesystem, where the mode is `0777`. Do not store secrets in
  either CAO home.
- `OPENCODE_CONFIG_DIR` does **not** follow `CAO_HOME_DIR`. CAO 2.5.3 computes
  it as `Path.home() / ".aws" / "opencode"` with no environment override, and
  then sets `OPENCODE_CONFIG`/`OPENCODE_CONFIG_DIR` itself at launch. Do not
  assume exporting either variable relocates it.
- Worktree isolation bounds accidental conflicts, not malicious behavior. A
  worker shell can still access the host and network.
- Workers must commit their work before their terminal is torn down: CAO's
  worktree cleanup force-removes uncommitted changes and preserves only
  committed branches.

## Validation before reporting completion

For documentation-only changes:

```bash
bash -n scripts/doctor.sh
bash scripts/doctor.sh
git status --short
```

For future code changes, also run the relevant tests, lint, and type checks.
Report commands run, exit status, and any checks that could not be performed.
Never claim a check passed when it was skipped or failed.
