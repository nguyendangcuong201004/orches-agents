# orches-agents

Local-first, multi-agent coding orchestration for this workstation and its Git
repositories, built on [AWS Labs CLI Agent Orchestrator
(CAO)](https://github.com/awslabs/cli-agent-orchestrator).

**Status: Phase 01 — foundation.** The repository, documentation, and
read-only environment doctor exist. CAO is not installed yet, and no Planner,
Worker, Reviewer, or orchestration workflow has been implemented.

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

The design was checked against the official CAO documentation on
**2026-11-14**:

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
  `~/.aws/cli-agent-orchestrator/` with owner-only permissions and a 14-day
  retention default.

Version notes:

- Latest PyPI release observed: **2.5.4**. Its PyPI metadata declares Python
  `>=3.10`, while the official README states **Python 3.11+** and **tmux 3.3+**.
  This project follows the stricter documented requirement (Python 3.11+).
- Provider support and behavior differ. OpenCode support is marked
  **experimental** by CAO. Codex tool restrictions are prompt-based, not hard
  sandbox enforcement; a named `codexProfile` with a read-only sandbox is
  required for a trustworthy Reviewer.

No local CAO installation was available during this audit, so the official
GitHub documentation on `main` and the corresponding source were used. This is
a documentation limitation: re-verify these details against the exact CAO
version installed in TASK 02.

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

Provider authentication is performed manually and lives outside this
repository. Never commit credentials, tokens, or `.env` files.

## Quick start

```bash
bash scripts/doctor.sh
```

The doctor is read-only. It prints PASS/WARN/FAIL results and exits non-zero
while any FAIL remains. In the audited environment, `tmux 3.2a` is below CAO's
3.3+ requirement, and CAO itself is not installed yet; both are expected to be
addressed in TASK 02.

See [docs/setup.md](docs/setup.md) for the full environment audit and future
installation procedure.

## Repository layout

```text
orches-agents/
├── README.md
├── AGENTS.md                 # instructions for AI coding agents
├── docs/
│   ├── architecture.md       # components, trust boundaries, data flow
│   ├── roadmap.md            # phased plan with acceptance criteria
│   └── setup.md              # environment baseline and future setup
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
- Report suspected secret exposure immediately; rotate the credential first.

## Roadmap

The next task is **TASK 02 — Install and Validate AWS CAO**. It is not part of
this phase and has not been started.
