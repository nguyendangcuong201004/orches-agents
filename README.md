# orches-agents

Local-first, multi-agent coding orchestration for this workstation and its Git
repositories, built on [AWS Labs CLI Agent Orchestrator
(CAO)](https://github.com/awslabs/cli-agent-orchestrator).

**Status: Phase 02 — CAO installed and validated.** The repository,
documentation, environment doctor, and a pinned local CAO installation exist.
No Planner, Worker, Reviewer, agent profile, or orchestration workflow has been
implemented yet.

## Purpose

This repository holds the configuration and engineering assets for a
supervisor-led AI coding team:

- agent profiles and provider-specific settings;
- orchestration conventions and workflow definitions;
- Git isolation and quality-gate scripts;
- tests, runbooks, and observability artifacts.

It does **not** vendor, fork, or reimplement CAO's orchestration engine. CAO
owns sessions, terminal management, delegation, and agent lifecycle; this
repository owns the profiles and policies that run on top of it.

## Installed baseline

TASK 02 was completed on **2026-11-14** with these user-local components:

| Component | Version | Location |
| --- | --- | --- |
| tmux | 3.7c | `~/.local/opt/tmux-3.7c/bin/tmux`, linked as `~/.local/bin/tmux` |
| CAO | 2.5.3 (pinned) | uv tool environment at `~/.local/share/uv/tools/cli-agent-orchestrator` |
| CAO executables | 2.5.3 | `~/.local/bin/{cao,cao-server,cao-mcp-server,cao-ops-mcp-server}` |
| CAO Python runtime | 3.13.0 | Isolated uv tool interpreter; system `python3` remains 3.10.12 |
| Ubuntu tmux | 3.2a | `/usr/bin/tmux`, preserved and shadowed by the user-local build |

The full installation record, rollback procedure, and limitations are in
[docs/setup.md](docs/setup.md).

## Target architecture

| Role | Intended implementation | Responsibility |
| --- | --- | --- |
| Supervisor | CAO `code_supervisor` profile + local `cao-server` | Manage the session, delegate work, track execution status, enforce task ordering, and collect results. |
| Planner | Claude Code via CAO's `claude_code` provider | Analyze requirements, produce an implementation plan, and decompose work into bounded tasks. Read-only where possible. |
| Workers | OpenCode via CAO's `opencode_cli` provider, initially using DeepSeek models where available | Implement scoped tasks in isolated Git worktrees, run tests, and commit work on dedicated branches. |
| Reviewer | Codex CLI via CAO's `codex` provider | Independently inspect diffs, tests, regressions, and security concerns using a read-only Codex sandbox. |
| Git integration | Git + CAO worktree support + project scripts | Isolate parallel work, control commits, prepare pull requests. No automatic merges. |
| Quality gates | Project scripts | Tests, lint, type checking, bounded retry loops, and explicit human approval. |
| Observability | CAO logs/status + project run records | Session output, task state, failure reports, and later usage/cost visibility. |

These are target-state components. See [docs/architecture.md](docs/architecture.md)
for boundaries and [docs/roadmap.md](docs/roadmap.md) for the phased plan.

## What CAO provides (verified baseline)

The design was checked against the official CAO documentation and the installed
**2.5.3** release on **2026-11-14**:

- CAO runs a local `cao-server`, starts provider CLIs in isolated **tmux**
  sessions/windows, and exposes supervisor tools such as `assign` (non-blocking),
  `handoff` (blocking), and `send_message` (inbox delivery).
- Agent profiles are Markdown files with YAML frontmatter. Required fields are
  `name` and `description`; common optional fields include `provider`, `role`,
  `allowedTools`, `mcpServers`, and `model`.
- Multiple providers can participate in one session, and a worker profile can
  override its parent's provider.
- Agents start in the supervisor's current working directory by default.
  Explicit per-delegation `working_directory` support is opt-in through
  `CAO_ENABLE_WORKING_DIRECTORY=true`.
- Worktree isolation exists as a Phase 1 `use_worktree` option on `handoff` and
  `assign` in the current CAO source. It creates `.cao/worktrees/<terminal_id>`
  on branch `cao/<terminal_id>`. There is no merge-back or pull-request
  automation in CAO.
- CAO's HTTP API defaults to `http://localhost:9889`. A default local install
  has authentication disabled, so API access is effectively operator access.
- Terminal snapshots and logs live under
  `~/.aws/cli-agent-orchestrator/` with a 14-day retention default. CAO requests
  owner-only permissions, but on this host `~/.aws` is a symlink to the Windows
  9p filesystem and the observed mode is `0777` (see
  [docs/setup.md](docs/setup.md)).

Version notes:

- The project installs **2.5.3**, the release selected for TASK 02. PyPI also
  published **2.5.4** on the audit date; it was not adopted because TASK 02
  requires a pinned 2.5.3 installation. Do not run `cao update`.
- CAO metadata declares Python `>=3.10`, while the official README states
  **Python 3.11+** and **tmux 3.3+**. This project follows the stricter
  documented requirement (Python 3.11+) and installs CAO on Python 3.13.
- Provider support and behavior differ. OpenCode support is marked
  **experimental** by CAO. Codex tool restrictions are prompt-based, not hard
  sandbox enforcement; a named `codexProfile` with a read-only sandbox is
  required for a trustworthy Reviewer.

The installed CLI's `--help` output and package source were used to verify the
server flags and health endpoint. Details that depend on provider versions must
still be re-checked when profiles are created in TASK 03.

## Prerequisites

- Ubuntu on WSL2 (this workstation: Ubuntu 22.04.4 LTS, WSL2)
- Git
- Python **3.11+** for CAO
- [uv](https://docs.astral.sh/uv/) and `uvx`
- **tmux 3.3+**
- Node.js 18+ and npm for Node-based provider CLIs
- At least one authenticated provider CLI:
  - Claude Code (`claude`)
  - OpenCode (`opencode`)
  - Codex CLI (`codex`)
- Optional: GitHub CLI (`gh`) for the later pull-request workflow

All required components are already installed locally; see
[Installed baseline](#installed-baseline). Provider authentication is performed
manually and lives outside this repository. Never commit credentials, tokens,
or `.env` files.

## Quick start

Check the environment, start the local server, and verify it:

```bash
bash scripts/doctor.sh

# Localhost only. Leave this running in a dedicated terminal.
cao-server --host 127.0.0.1 --port 9889

# In another terminal:
curl -fsS http://127.0.0.1:9889/health
```

Open the Web UI at <http://localhost:9889>. Stop the server with `Ctrl-C` in its
terminal. The status response identifies the tmux backend and reports whether
the `claude` CLI is available; it does not authenticate providers.

The doctor is read-only. It prints PASS/WARN/FAIL results and exits non-zero
while any FAIL remains. The expected remaining WARN is the untouched system
Python 3.10.12; CAO runs in its isolated Python 3.13 tool environment.

See [docs/setup.md](docs/setup.md) for the installation record, rollback steps,
and troubleshooting.

## Repository layout

```text
orches-agents/
├── README.md
├── AGENTS.md                 # instructions for AI coding agents
├── docs/
│   ├── architecture.md       # components, trust boundaries, data flow
│   ├── roadmap.md            # phased plan with acceptance criteria
│   └── setup.md              # installation record, operations, rollback
├── scripts/
│   └── doctor.sh             # read-only environment diagnostics
└── .gitignore
```

Agent profiles, workflows, and gate scripts will be added only in their
respective phases.

## Engineering principles

1. **Use documented CAO capabilities.** Prefer profiles, `assign`, `handoff`,
   sessions, and worktrees over custom orchestration infrastructure.
2. **Provider-agnostic by design.** Provider names belong in profiles and
   adapters, not in orchestration logic. Do not hardcode a single model vendor.
3. **Least privilege.** Supervisors orchestrate, planners read, reviewers do
   not write, and workers get only the tools their task needs. `--yolo` is
   forbidden.
4. **Isolate before parallelizing.** Parallel workers must not share a mutable
   working tree.
5. **Humans own merges.** Automation may prepare a pull request; only a human
   approves and merges it.
6. **No secrets in the repository.** Credentials stay in provider-native stores
   or a local, ignored environment file.
7. **Local-first.** No cloud provisioning, no account changes, and no paid AI
   runs without explicit approval.
8. **Verify, don't guess.** CLI flags and configuration schemas must come from
   installed `--help` output or official documentation.

## Documentation

- [Architecture](docs/architecture.md)
- [Roadmap](docs/roadmap.md)
- [Setup and environment audit](docs/setup.md)
- [Agent instructions](AGENTS.md)

## Security

- CAO's local API and the provider CLIs run with your OS user's privileges.
- A Git worktree is a change-isolation tool, **not a security sandbox**. A
  worker with shell access can still read files outside the worktree and reach
  the network unless the provider or OS enforces otherwise.
- Do not expose `cao-server` beyond localhost.
- Do not give agents production credentials.
- CAO's data directory currently has broad permissions because it resolves to
  the Windows filesystem; do not store secrets there.
- Report suspected secret exposure immediately; rotate the credential first.

## Roadmap

Phase 02 is complete. The next task is **TASK 03 — Configure Supervisor and
Planner**, which covers the first least-privilege agent profiles. It has not
been started. See [docs/roadmap.md](docs/roadmap.md).
