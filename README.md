# orches-agents

Local-first, multi-agent coding orchestration for this workstation and its Git
repositories, built on [AWS Labs CLI Agent Orchestrator
(CAO)](https://github.com/awslabs/cli-agent-orchestrator).

**Status: Phase 03 in progress — Supervisor, Planner and Reviewer configured; Worker
configured but blocked.** The repository, documentation, environment doctor, a
pinned local CAO installation, a secure ext4 CAO home, three Codex
agent profiles, and one OpenCode Worker profile exist. The Worker cannot be
installed or launched yet: CAO 2.5.3 hardcodes the OpenCode config directory to
a Windows mount that cannot be owner-only, and it launches OpenCode v1 flags
that the installed v2 CLI rejects. Both are recorded in
[docs/model-routing.md](docs/model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).
The Reviewer is installed and sandbox-tested without inference; inherited MCP
configuration remains a runtime security caveat. No CAO orchestration workflow
exists and no agent has run a live task.

A separate **trusted-local personal workflow** invokes the installed Codex and
OpenCode CLIs directly with pinned models. Manual stages require typed
confirmation and never publish. A separate autonomous mode can publish a
feature-branch PR only when explicitly authorized at run creation; it never
merges. It is a convenience path, not a security sandbox or CAO session. The
autonomous publishing pipeline is mock-tested; real GitHub publication has not
been piloted. See [docs/personal-workflow.md](docs/personal-workflow.md).

## Trusted-local personal workflow

For a personal repository, the workflow can be started without CAO:

```bash
scripts/personal.sh plan --repo /path/to/repository --task /tmp/task.md
scripts/personal.sh approve --run-dir <run-directory>
scripts/personal.sh implement --run-dir <run-directory>
scripts/personal.sh review --run-dir <run-directory>
scripts/personal.sh status --run-dir <run-directory>
scripts/personal.sh demo
```

Each run keeps the plan, prompts, logs, exact diff (including untracked files),
review, and a preserved Git worktree in one directory under
`~/.local/state/orches-agents/personal-runs`. Worker shell access is denied by
default; `--allow-worker-shell` requires a second typed confirmation. The
worktree isolates changes, not filesystem or network access. The operator
retains every merge decision. Manual runs leave commit, push and PR decisions
to the operator; autonomous runs can be explicitly authorized to publish a
feature-branch PR.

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
| CAO home | — | `~/.local/state/orches-agents/cao` (ext4, `0700`), pinned by `CAO_HOME_DIR` |

TASK 03 was completed on **2026-11-14** and added:

| Component | Location |
| --- | --- |
| Supervisor profile | `profiles/supervisor.md` (Codex, installed into the CAO agent store) |
| Planner profile | `profiles/planner.md` (Codex, installed into the CAO agent store) |
| Codex security layers | `profiles/codex/orches_{supervisor,planner}.config.toml`, installed to `~/.codex/` |

TASK 04 was completed on **2026-11-14** and added:

| Component | Location | State |
| --- | --- | --- |
| Worker profile | `profiles/worker.md` | Validated; **not installed** (blocked) |

TASK 05 added `profiles/reviewer.md`, its installed named security layer, and
the [review contract](docs/review-contract.md). Its launch command and sandbox
were tested without a model turn; actual independent review is untested.

The full installation record, rollback procedure, and limitations are in
[docs/setup.md](docs/setup.md). Model routing and the two Worker blockers are in
[docs/model-routing.md](docs/model-routing.md).

## Target architecture

| Role | Intended implementation | Responsibility |
| --- | --- | --- |
| Supervisor | **Codex CLI** via CAO's `codex` provider, `profiles/supervisor.md` | Manage the session, delegate work, track execution status, enforce task ordering, and collect results. |
| Planner | **Codex CLI** via CAO's `codex` provider, `profiles/planner.md` | Analyze requirements, produce an implementation plan, and decompose work into bounded tasks. Read-only. |
| Workers | OpenCode via CAO's `opencode_cli` provider, `profiles/worker.md`, free DeepSeek model at the `max` variant | Implement scoped tasks in isolated Git worktrees, run tests, and commit work on dedicated branches. **Profile written; installation blocked by two upstream limitations.** |
| Reviewer | Codex CLI via CAO's `codex` provider, `profiles/reviewer.md` | Independently inspect diffs, tests, regressions, and security concerns. Installed and sandbox-tested; runtime review not tested. |
| Git integration | Git + CAO worktree support + project scripts | Isolate parallel work, control commits, prepare pull requests. No automatic merges. |
| Quality gates | Project scripts | Tests, lint, type checking, bounded retry loops, and explicit human approval. |
| Observability | CAO logs/status + project run records | Session output, task state, failure reports, and later usage/cost visibility. |

The Supervisor, Planner and Reviewer are Codex-based; the Worker is OpenCode-based. The
provider and model identifiers, what was verified about them, and what remains
untested are recorded in [docs/model-routing.md](docs/model-routing.md). Claude
Code is not part of the active architecture; it remains a documented future
option.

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
  `allowedTools`, `mcpServers`, `model`, `codexProfile`, and `codexConfig`.
  `delegateTools` is not accepted by CAO 2.5.3's validator.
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
- Terminal snapshots and logs live under CAO's home directory with a 14-day
  retention default. Since TASK 03 the home is
  `~/.local/state/orches-agents/cao` (ext4, `0700`, owner-only), pinned through
  `CAO_HOME_DIR` by `scripts/cao-env.sh`. CAO's default home,
  `~/.aws/cli-agent-orchestrator`, resolves through the `~/.aws` symlink to the
  Windows 9p filesystem, where the requested `0700` is observed as `0777` (see
  [docs/setup.md](docs/setup.md)).

Version notes:

- The project installs **2.5.3**, the release selected for TASK 02. PyPI also
  published **2.5.4** on the audit date; it was not adopted because TASK 02
  requires a pinned 2.5.3 installation. Do not run `cao update`.
- CAO metadata declares Python `>=3.10`, while the official README states
  **Python 3.11+** and **tmux 3.3+**. This project follows the stricter
  documented requirement (Python 3.11+) and installs CAO on Python 3.13.
- Provider support and behavior differ. OpenCode support is marked
  **experimental** by CAO. Codex tool allowlists are prompt-based, so the only
  hard control is a named `codexProfile` with a read-only sandbox; CAO launches
  Codex with `--yolo` unless that profile is set and `allowedTools` contains no
  `"*"`.
- CAO 2.5.3's OpenCode provider is a **v1** integration: it launches
  `opencode --agent … --model …`, and it hardcodes the OpenCode config root to
  `~/.aws/opencode` with no override. The installed OpenCode is **v2.3.0**,
  whose root command rejects both flags and requires `mini --standalone`. Both
  facts block the Worker; see
  [docs/model-routing.md](docs/model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).

The installed CLI's `--help` output and package source were used to verify the
server flags and health endpoint. Provider behavior was re-verified against the
installed Codex CLI 0.167.0 and OpenCode 2.3.0; see
[docs/model-routing.md](docs/model-routing.md).

## Prerequisites

- Ubuntu on WSL2 (this workstation: Ubuntu 22.04.4 LTS, WSL2)
- Git
- Python **3.11+** for CAO
- [uv](https://docs.astral.sh/uv/) and `uvx`
- **tmux 3.3+**
- Node.js 18+ and npm for Node-based provider CLIs
- At least one authenticated provider CLI:
  - Codex CLI (`codex`) — required by the active Supervisor and Planner
  - OpenCode (`opencode`) — the Worker provider; CAO 2.5.3 cannot launch v2,
    so the Worker is configured but not installed
  - Claude Code (`claude`) — optional, not part of the active architecture
- Optional: GitHub CLI (`gh`) for the later pull-request workflow

All required components are already installed locally; see
[Installed baseline](#installed-baseline). Provider authentication is performed
manually and lives outside this repository. Never commit credentials, tokens,
or `.env` files.

## Quick start

Check the environment, install the profiles, start the local server, and verify
it:

```bash
bash scripts/doctor.sh

# One-time: install the Codex layers and agent profiles.
bash scripts/cao-env.sh codex-install
bash scripts/cao-env.sh cao install ./profiles/supervisor.md
bash scripts/cao-env.sh cao install ./profiles/planner.md
bash scripts/cao-env.sh cao install ./profiles/reviewer.md

# Localhost only. Leave this running in a dedicated terminal.
scripts/cao-env.sh cao-server --host 127.0.0.1 --port 9889

# In another terminal:
curl -fsS http://127.0.0.1:9889/health
```

Do **not** install the Worker profile yet. `bash scripts/cao-env.sh cao install
--provider opencode_cli ./profiles/worker.md` would write state to
`~/.aws/opencode`, which cannot be owner-only on this host, and the resulting
agent could not be launched by CAO 2.5.3. See
[docs/model-routing.md](docs/model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).

`scripts/cao-env.sh` pins `CAO_HOME_DIR` to the secure ext4 runtime directory.
Use it as a wrapper (as above) so `cao`, `cao-server`, and their MCP
subprocesses all resolve the same home. It can also be sourced from Bash or
zsh to export the variable into the current shell.

Open the Web UI at <http://localhost:9889>. Stop the server with `Ctrl-C` in its
terminal. The status response identifies the tmux backend and reports whether
the `claude` CLI is available; it does not authenticate providers.

The doctor is read-only. It prints PASS/WARN/FAIL results and exits non-zero
while any FAIL remains. Expected WARNs include the untouched system Python,
the blocked Worker, the OpenCode v2 and 9p incompatibilities, and a feature
branch when in use; CAO runs in its isolated Python 3.13 tool environment.

No agent is launched by any of these commands. Launching a Supervisor session
requires explicit operator authorization and is a later phase.

See [docs/setup.md](docs/setup.md) for the installation record, rollback steps,
and troubleshooting.

## Repository layout

```text
orches-agents/
├── README.md
├── AGENTS.md                 # instructions for AI coding agents
├── docs/
│   ├── architecture.md       # components, trust boundaries, data flow
│   ├── model-routing.md      # model identifiers and verification status
│   ├── review-contract.md    # evidence-based review output
│   ├── roadmap.md            # phased plan with acceptance criteria
│   └── setup.md              # installation record, operations, rollback
├── profiles/
│   ├── supervisor.md         # Codex Supervisor (orchestration only)
│   ├── planner.md            # Codex Planner (read-only)
│   ├── worker.md             # OpenCode Worker (write scope; not installed)
│   ├── reviewer.md           # independent read-only Reviewer
│   └── codex/
│       ├── orches_supervisor.config.toml   # Codex security layer
│       ├── orches_planner.config.toml      # Codex security layer
│       └── orches_reviewer.config.toml     # Codex security layer
├── scripts/
│   ├── cao-env.sh            # pin CAO_HOME_DIR; install Codex layers
│   └── doctor.sh             # read-only environment diagnostics
└── .gitignore
```

The Worker profile exists but is not installed; workflows and gate scripts
remain future work.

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
- [Model routing and verification](docs/model-routing.md)
- [Review contract](docs/review-contract.md)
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
- The active Codex profiles enforce a read-only sandbox. That control lives in
  `~/.codex/<name>.config.toml`, not in prompt text, and a `"*"` entry in
  `allowedTools` silently disables it.
- `~/.aws/opencode` still resolves to the Windows filesystem and is not
  owner-only. Do not store secrets there.
- Report suspected secret exposure immediately; rotate the credential first.

## Roadmap

Phase 02 is complete, and Phase 03 is in progress: the Supervisor and Planner
and Reviewer profiles exist, are installed, and are validated. The Worker profile
is written and validated but cannot be installed until its two upstream blockers
are resolved. A first authorized orchestration run remains future work.
See [docs/roadmap.md](docs/roadmap.md).
