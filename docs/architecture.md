# Architecture

## 1. Purpose and scope

`orches-agents` defines a local-first, multi-agent coding workflow on top of
AWS Labs CLI Agent Orchestrator (CAO). The system separates four concerns:

1. **Orchestration** — CAO sessions, terminals, delegation, and lifecycle.
2. **Work definition** — agent profiles, task briefs, and workflow conventions.
3. **Change isolation** — Git worktrees, branches, and commits.
4. **Quality and approval** — tests, lint, review, and a human merge decision.

CAO is an external dependency. This repository consumes its documented
interfaces; it does not modify or reimplement its engine.

The components below are the target design. Phase 02 installed the local CAO
runtime (2.5.3) and a compatible tmux. TASK 03 added the first two agent
profiles — Codex-based Supervisor and Planner — and moved CAO's data directory
to an owner-only ext4 path. TASK 04 added an OpenCode Worker profile but did not
install it: two upstream limitations block a safe install (see §4.3). The
Reviewer profile is installed and sandbox-tested in TASK 05; actual review and
workflow phases remain future work.

## 2. Verified CAO baseline

The design was checked against CAO's official documentation and source, and
against the installed CAO **2.5.3** release, on 2026-11-14:

- CAO runs a local `cao-server`, creates tmux sessions/windows, and launches
  full provider CLI processes with their native authentication.
- A supervisor delegates through MCP tools: `assign` (non-blocking), `handoff`
  (blocking), and `send_message` (inbox delivery). Workers can report back
  through the CAO callback protocol.
- Agent profiles are Markdown with YAML frontmatter. `provider`, `role`,
  `allowedTools`, `model`, `codexProfile`, `codexConfig`, and `mcpServers` are
  supported. `delegateTools` is **not** a valid field in CAO 2.5.3: the
  validator rejects it as an unexpected property. A delegation ceiling is
  therefore expressed with `allowedTools` plus which profiles are installed.
- A profile's `codexProfile` names a Codex configuration layer at
  `$CODEX_HOME/<name>.config.toml`. CAO launches `codex --profile <name>` when
  this is set, which is the only way to keep Codex's sandbox and approval policy
  in effect. If `allowedTools` contains `"*"`, CAO launches `codex --yolo`
  instead and discards the named profile.
- A worker profile may select a different provider from its supervisor, so
  mixed-provider sessions are supported.
- By default agents start in the supervisor's current working directory.
  Per-delegation `working_directory` is an opt-in feature gated by
  `CAO_ENABLE_WORKING_DIRECTORY=true`.
- CAO's worktree service is a Phase 1 `use_worktree` option on `handoff` and
  `assign`. It creates `.cao/worktrees/<terminal_id>` on branch
  `cao/<terminal_id>`. It does not merge work back or open pull requests.
- Terminal state detection is provider-specific. The common states are `IDLE`,
  `PROCESSING`, `WAITING_USER_ANSWER`, `COMPLETED`, and `ERROR`, but extraction
  and readiness markers depend on the provider CLI version.
- CAO's HTTP API defaults to `localhost:9889`. A default installation has
  authentication disabled; the API must be treated as operator-equivalent.
- Terminal snapshots and logs are stored under CAO's home directory with a
  14-day retention default. Since TASK 03 the home is
  `~/.local/state/orches-agents/cao` (ext4, mode `0700`, owner-only), set through
  `CAO_HOME_DIR` by `scripts/cao-env.sh`. CAO's default home
  `~/.aws/cli-agent-orchestrator` is on the Windows 9p filesystem, where the
  requested `0700` is observed as `0777`.

Version notes: the installed and pinned release is **2.5.3**. PyPI also
published 2.5.4 on the installation date, but it was not adopted. CAO metadata
declares Python `>=3.10`, while the official README requires Python 3.11+;
this project installs CAO on an isolated Python 3.13 runtime. The `cao update`
command must not be used while the pin is in effect.

## 3. System context

```text
                        +---------------------------+
                        | Human operator            |
                        | - provides task brief     |
                        | - approves merges         |
                        +-------------+-------------+
                                      |
                                      | local CLI / approval
                                      v
+-----------------------------------------------------------------------+
| Workstation (Ubuntu on WSL2), same OS user                            |
|                                                                       |
|  +---------------------------+        +----------------------------+  |
|  | CAO supervisor            |        | cao-server                 |  |
|  | supervisor.md (Codex)     |<------>| sessions, tmux, status,    |  |
|  | orchestration policy      |  MCP   | profiles, worktrees        |  |
|  +------+------+------+------+        +----------------------------+  |
|         |      |      |                                                |
| handoff |      |      | assign / send_message                          |
|         v      v      v                                                |
|  +-----------+ +-----------+ +-----------+                            |
|  | Planner   | | Worker A  | | Worker B  |                            |
|  | Codex     | | OpenCode  | | OpenCode  |                            |
|  | read-only | | worktree  | | worktree  |                            |
|  +-----+-----+ +-----+-----+ +-----+-----+                            |
|        |             |             |                                  |
|        | plan        | commits     | commits                          |
|        v             v             v                                  |
|  +---------------------------------------------------------+          |
|  | Git repository + per-worker worktrees                   |          |
|  | main stays operator-controlled; cao/<terminal_id>       |          |
|  +-----------------------------+---------------------------+          |
|                                | diff / commits                       |
|                                v                                      |
|  +---------------------------+  +----------------------------+        |
|  | Reviewer (Codex)          |  | Quality gates              |        |
|  | read-only sandbox         |  | tests, lint, type check    |        |
|  +-------------+-------------+  +-------------+--------------+        |
|                |                              |                       |
|                +--------------+---------------+                       |
|                               v                                       |
|                    +------------------------+                         |
|                    | Human approval gate    |                         |
|                    | no automatic merge     |                         |
|                    +-----------+------------+                         |
|                                |                                      |
|                                v                                      |
|                    Git remote / pull request (later phase)             |
+-----------------------------------------------------------------------+
```

## 4. Component responsibilities

### 4.1 CAO server and supervisor

**Owns:** session lifecycle, tmux windows, agent launch, provider selection,
MCP delegation transport, terminal status, agent-profile installation, and
Phase 1 worktree provisioning.

**Supervisor policy (this repository):**

- Decompose the task into independent, bounded work items.
- Select a provider/profile per work item.
- Launch workers only when their write scopes do not overlap.
- Track task state and dependencies in a run record.
- Route review findings back to the responsible worker.
- Enforce the retry bound and escalate on exhaustion.
- Request human approval before any merge.

The supervisor is not a general-purpose coding agent. Its profile uses
`role: supervisor` and only the tools needed for orchestration and reading
context.

**Implemented in TASK 03:** `profiles/supervisor.md`, provider Codex CLI, with
`allowedTools: ["@cao-mcp-server", "fs_read", "fs_list"]` and a named
`codexProfile` (`orches_supervisor`). The profile layer sets
`sandbox_mode = "read-only"`, `approval_policy = "never"`, and
`web_search = "disabled"`. The read-only sandbox is the verified control; the
other two are configured but not behaviorally observed. See
[model-routing.md](model-routing.md).

The Supervisor's agent shell cannot write. Its orchestration MCP server is
launched by Codex **outside** the sandbox, so `assign`, `handoff`, and
`send_message` still work. That was verified with a probe wrapper: the MCP
subprocess could write to `/tmp` and reach `127.0.0.1:9889` while the agent's own
shell could not. Delegation therefore does not require weakening the sandbox.

Delegation ceiling is expressed by `allowedTools` plus the set of installed
profiles. CAO 2.5.3 has no `delegateTools` field.

CAO provides scripted and YAML workflows, but its documentation does not
describe a generic DAG scheduler for arbitrary task dependencies. The
supervisor remains responsible for the project's task graph and ordering rules.
Do not describe CAO as providing capabilities it does not document.

### 4.2 Planner

**Provider:** Codex CLI (`codex`), selected per profile.

**Implemented in TASK 03:** `profiles/planner.md`. It declares `role: planner`, a
project-defined role mapped in CAO settings to `["fs_read", "fs_list"]`. It
declares no `mcpServers`, so CAO does not explicitly configure orchestration
tools for it. Inherited Codex or plugin tools are not ruled out; absence from
the profile alone does not prove it cannot delegate.

**Responsibilities:**

- Read requirements and relevant repository context.
- Identify affected components, risks, and test strategy.
- Produce a plan with ordered tasks, file scopes, and acceptance checks.
- Decompose tasks so that parallel workers do not edit the same files.

**Constraints:**

- Read-only by default; no commits, no merges.
- No access to production credentials.
- The plan is an artifact, not an authorization to execute. The supervisor
  applies the project's task policy before launching workers.

**Enforcement strength:** Codex tool allowlists are prompt-based, so the
enforced control is the named `codexProfile` (`orches_planner`), which sets
`sandbox_mode = "read-only"`. This was verified with
`codex --profile orches_planner sandbox -- <cmd>`: writes inside it fail with
`Read-only file system`, and the same command with
`-c 'sandbox_mode="workspace-write"'` succeeds, which shows the layer is what
enforces it. The absence of `mcpServers` is a profile-level guarantee, not a
sandbox feature: adding one would grant that server's tools even with a read-only
filesystem.

The Planner runs with a higher reasoning effort than the Supervisor because
planning is context-heavy and its decisions have more downstream cost. See
[model-routing.md](model-routing.md).

Claude Code remains a supported CAO provider and a documented future option, but
it is **not** part of the active architecture.

### 4.3 Workers

**Provider:** OpenCode (`opencode_cli`), model
`opencode/deepseek-v4.1-flash-free#max` — the free tier at the `max` reasoning
variant. The paid `opencode/deepseek-v4.1-flash` is a different model and is
never a fallback.

**Status:** profile written and validated in TASK 04 (`profiles/worker.md`);
**not installed**. Two upstream limitations block it; both are recorded in full
in [model-routing.md §5](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).

1. CAO 2.5.3 hardcodes the OpenCode config root to `~/.aws/opencode` with no
   override, and that path is a 9p Windows mount where POSIX modes are not
   stored — so OpenCode runtime state cannot be owner-only there.
2. CAO 2.5.3 launches OpenCode v1 flags (`--agent`, `--model`), but the
   installed OpenCode 2.3.0 is a v2 CLI whose root command rejects both and
   requires `mini --standalone`.

**Responsibilities:**

- Implement one bounded task in an isolated worktree.
- Run the task's required checks.
- Commit changes to the worker branch before finishing.
- Return a concise summary: files changed, commands run, results, remaining
  risks.

**Constraints:**

- One worker per worktree; never two writers in one tree.
- No direct pushes to `main`, no merges, no pull-request approval.
- No secrets, cloud provisioning, or out-of-scope writes.
- The worker must not rely on uncommitted files: CAO's worktree teardown
  force-removes the working tree, and only committed branches are preserved.

**Permission model.** OpenCode permissions are written at install time from the
profile's `allowedTools`; `cao launch --yolo` does not widen them at runtime. The
Worker grants `fs_*` and `execute_bash`, which yields `read`/`glob`/`grep`,
`edit`/`write`, and `bash`. `task`, `question`, `webfetch`, `websearch`, and
`codesearch` are hardcoded denials. A project-local `opencode.json` can override
CAO's managed tool wiring, so the repository must not carry conflicting local
OpenCode configuration.

**No delegation, deliberately.** The Worker does not list `@cao-mcp-server`. CAO
grants MCP tools per server, so that single entry would also authorize
`assign`, `handoff`, `assign_elastic`, and the `workflow_*` dispatch tools,
letting a Worker mint new terminals under another profile and bypass the
Supervisor's approval gate. Worker reporting therefore relies on blocking
`handoff` capturing the final response, not on a callback tool.

**No sandbox.** OpenCode exposes no equivalent to Codex's `sandbox_mode`, and
CAO adds none. A Worker with `execute_bash` is a fully-trusted local process: it
can read any file the operator can read and reach the network. Worktree
isolation prevents accidental overlap between Workers; it does not contain them.
See §9 for how the enforcement layers differ.

### 4.4 Reviewer

**Provider:** Codex CLI (`codex`).

**Status:** `profiles/reviewer.md` and its separate `orches_reviewer` security
layer are installed and validated. A no-inference sandbox probe read the
repository, denied a disposable repository write with `EROFS`, and denied a
network socket with `EPERM`. The built command selects the named profile, model
and effort without a bypass flag or injected MCP overrides. Actual review and
separate-session independence are untested.

**Responsibilities:**

- Independently inspect the diff, commit history, tests, and relevant context.
- Look for correctness defects, regressions, security issues, and missing tests.
- Return a structured verdict: approve, request changes, or block, with
  evidence.

**Constraints:**

- Read-only. The Reviewer must not modify the worktree or commit.
- Must run under a named Codex profile with a read-only sandbox and a
  non-interactive approval policy. Do not rely on prompt-only restrictions.
- Must run in a separate execution context from the author and Planner, and
  independently verify their claims.

CAO launches Codex with `--yolo` by default, which makes Codex sandbox settings
inert. A `codexProfile` that sets `sandbox_mode = "read-only"` and
`approval_policy = "never"` is the supported way to avoid that. The Reviewer
profile must not use `allowedTools: ["*"]` or `--yolo`, because either would
restore the bypass.

The Reviewer explicitly overrides the built-in `reviewer` role's broader
defaults with `fs_read` and `fs_list` and declares no MCP servers. CAO's Codex
allowlist is prompt-based, and inherited Codex MCP servers or CAO plugins may
still be delivered outside the agent shell sandbox. An empty MCP map does not
remove inherited servers. Complete MCP and automatic-network denial is not
verified. **Do not launch the Reviewer** until unauthorized capabilities are
ruled out. See [compatibility-remediation-plan.md](compatibility-remediation-plan.md)
and [review-contract.md](review-contract.md).

### 4.5 Git integration layer

**Owns:** worktree creation policy, branch naming, commit validation, diff
collection, and later pull-request preparation.

**Does not own:** CAO's internal worktree implementation. Where CAO's Phase 1
`use_worktree` support is sufficient, use it. Add project scripts only for
missing policy (for example, verifying that a worker committed before teardown
or collecting a review bundle).

### 4.6 Quality-gate layer

**Owns:** deterministic checks and the retry/escalation policy.

Initial gates are expected to include:

- tests for the affected area;
- lint;
- type checking where the language supports it;
- secret scanning before any commit leaves the workstation;
- a clean working tree and a valid branch/commit record.

Gates run independently of the worker's self-report. A worker saying "tests
pass" is not evidence.

### 4.7 Human operator

**Owns:** task authorization, credentials, paid-usage approval, and the final
merge decision. The operator is the only actor allowed to approve a merge.

## 5. Trust boundaries

| Boundary | What crosses it | Required posture |
| --- | --- | --- |
| Operator → CAO API | Session creation, prompts, terminal input, approval actions | Localhost only. Default CAO auth is disabled; treat every local caller as an operator. Never bind to a public interface. |
| Supervisor → worker | Delegated task text, profile selection, working directory, tool ceiling | Validate task scope. Enforce the delegation ceiling. Do not pass secrets in prompts. |
| Worker → Git repository | File writes, commits, branch updates | One worktree per writer. `main` is not a worker target. Review the diff before merge. |
| Agent → host filesystem | Reads/writes through provider tools and shell | A worktree isolates changes, not access. Same-user agents can read other paths. Use OS-level isolation for stronger guarantees. |
| Agent → network | Web fetch, package installs, provider API calls | Deny by default where the provider supports it. A shell-capable worker can often bypass prompt-level restrictions. |
| Agent ↔ secret stores | Provider credentials, cloud credentials, SSH keys | Keep credentials out of the repo and out of prompts. Do not run agents with production credentials. |
| Agent output → supervisor | Claims, summaries, review verdicts | Treat as untrusted data. Verify with commands and diffs, not assertions. |
| Local repo → Git remote | Commits, branches, pull requests | Human approval before push/merge. No force-push to shared branches. |

### Worktrees are not sandboxes

CAO's worktree support prevents parallel workers from overwriting each other's
files. It does not prevent a worker from:

- reading files outside the worktree with shell access;
- reaching the network;
- running destructive commands against the host;
- reading provider credentials available to the same OS user.

Containment requires OS/container-level isolation, restricted provider tools,
and a dedicated low-privilege account. Those controls are a later hardening
phase, not a property of Git worktrees.

## 6. Planned execution lifecycle

These are project-level states, not CAO API enums. CAO itself reports terminal
states such as `IDLE`, `PROCESSING`, `WAITING_USER_ANSWER`, `COMPLETED`, and
`ERROR`.

| State | Entry condition | Exit condition |
| --- | --- | --- |
| `REQUESTED` | Operator supplies a task brief | Supervisor accepts and records scope |
| `PLANNING` | Planner is launched | Plan artifact returned |
| `PLANNED` | Plan validated against repository constraints | Tasks are ready for assignment |
| `RUNNING` | Workers are assigned to isolated worktrees | All tasks report success or failure |
| `REVIEWING` | Diffs and gate results are ready | Reviewer returns a verdict |
| `CHANGES_REQUESTED` | Reviewer or a gate finds issues | Worker fixes; retry budget remains |
| `GATE_FAILED` | A deterministic check fails | Bounded retry or escalation |
| `AWAITING_APPROVAL` | Review and gates pass | Human approves or rejects |
| `APPROVED` | Human approves the exact diff/commit | Pull request prepared |
| `MERGED` | Human merges | Run closed |
| `CANCELLED` | Operator cancels | Resources cleaned up |

A failed review or gate must not silently become an approval. Retries are
bounded; when the budget is exhausted, the run stops and escalates to the
operator.

## 7. Data flow

1. The operator writes a task brief and authorizes the run.
2. The supervisor records the brief, repository, base commit, and constraints.
3. The Planner reads context and returns a plan with tasks, file scopes, and
   acceptance checks.
4. The supervisor validates the plan:
   - tasks are independent enough for the requested parallelism;
   - each task has a single writer and an isolated worktree;
   - required checks are defined;
   - no secrets or production credentials are requested.
5. Workers are assigned. Each worker gets a worktree and a bounded task.
6. Workers implement, run checks, commit to their branch, and return evidence.
7. The supervisor collects commits and diffs and runs the deterministic gates.
8. The Reviewer receives the diff and gate evidence and returns a verdict.
9. Failures return to the owning worker while retry budget remains.
10. A passing run enters `AWAITING_APPROVAL`. The operator reviews the diff and
    approves or rejects.
11. Only after approval is a pull request prepared. Merging remains a human
    action.

No step may skip from review to merge automatically.

## 8. Isolation and concurrency model

- **Session isolation:** one CAO session per task or small related task set.
- **Terminal isolation:** each agent runs in its own tmux window.
- **Write isolation:** each parallel writer gets a Git worktree.
- **Base revision:** worktrees are based on the repository's current `HEAD` at
  creation time; the run record captures that base commit.
- **Branch naming:** CAO's Phase 1 support uses `cao/<terminal_id>`; project
  policy may wrap this with a more descriptive name in a later phase, but must
  not change CAO's internal branch without re-verifying teardown behavior.
- **Teardown:** CAO force-removes the worktree and safely deletes the branch
  only if its commits are merged or unchanged. Unmerged branches are preserved
  for manual recovery. This is data-loss protection, not a merge workflow.
- **Main tree:** the operator's primary checkout remains the integration point.
  Workers do not write to it.

Parallelism is allowed only when file scopes are disjoint. If two tasks touch
the same file, serialize them or split the file responsibilities first.

### 8.1 The four enforcement layers are not interchangeable

Worker safety is often described as if a prompt or a worktree were a security
boundary. They are not. The layers differ in who enforces them and how hard they
are:

| Layer | Enforced by | What it actually prevents | Strength |
| --- | --- | --- | --- |
| Agent instructions (`profiles/*.md` body) | The model, by convention | Nothing on its own. Shapes behavior when the model complies. | Soft |
| OpenCode native permissions (`permission:` frontmatter) | OpenCode, fixed at `cao install` time | The 13 built-in tools: `read`, `write`, `edit`, `glob`, `grep`, `bash`, `task`, `question`, `webfetch`, `websearch`, `codesearch`, `skill`, `todowrite`. Allow/deny only; no patterns. | Hard, but coarse |
| CAO delegation ceiling (`allowedTools`) | CAO's `cao-mcp-server` | `assign`, `handoff`, `assign_elastic`, `workflow_run`, `workflow_resume`, `workflow_start` — but only as an all-or-nothing server grant. | Hard |
| Git worktree isolation | Git | Concurrent writers clobbering one tree. Nothing about file or network access outside the tree. | Structural, not security |
| OS sandbox | — | **Nothing provides this for OpenCode.** Codex has `sandbox_mode`; OpenCode does not, and CAO adds no wrapper. | Absent |

Consequences to state plainly:

- With `execute_bash`, a Worker can run any command the operator's user can run.
  `cat ~/.ssh/id_ed25519`, `curl` to an arbitrary host, and reads outside the
  worktree are all permitted by the tool policy.
- A worktree changes *which directory* the Worker starts in. It does not change
  what the process may touch.
- Prompt text saying "do not read credentials" is a behavioral instruction, not
  a control. The only hard filesystem boundary available today is the Codex
  `sandbox_mode` used by the Supervisor and Planner.
- Therefore a Worker must be treated as a fully-trusted local process. Isolation
  between Workers is for correctness and conflict avoidance, not containment.

## 9. Quality gates and bounded retries

A gate is a command with an explicit working directory, timeout, and expected
exit status. Gate results are recorded with the run, not inferred from agent
text.

Policy requirements for the implementation phase:

- every task declares its required gates before execution;
- gates run in the worker's worktree against the committed revision;
- a failure returns actionable output to the same worker;
- the retry count is explicit and enforced by the supervisor;
- exhausted retries stop the run and notify the operator;
- a reviewer "block" cannot be overridden by a worker or supervisor;
- no gate can approve a merge.

Exact commands, timeouts, and retry counts are deferred until the language and
project tooling are known.

## 10. Observability

**Available from CAO:**

- session and terminal status;
- terminal output and scrollback;
- per-terminal snapshots on teardown (`.scrollback` and `.snapshot.json`);
- server logs under CAO's data directory.

**Planned for this repository:**

- a run manifest containing task IDs, profiles/providers, base commit,
  worktrees, branches, commits, gate results, reviewer verdict, retry count,
  timestamps, and final state;
- a failure report that names the failing gate/task and links to logs;
- usage and cost estimates only where a provider exposes reliable data.

CAO documentation does not verify a unified usage/cost API across providers.
Any cost view must be labeled as an estimate unless it comes from an
authoritative provider billing source. Never present estimates as billed cost.

Run artifacts must not contain secrets. Redact environment values, tokens, and
credential-shaped strings before persisting logs.

## 11. Provider strategy

The design is provider-agnostic: orchestration logic refers to roles and
capabilities, while provider details live in agent profiles and thin adapters.

| Role | Provider (current or planned) | Enforcement notes |
| --- | --- | --- |
| Supervisor | Codex (`codex`) — implemented | `codexProfile: orches_supervisor` keeps `sandbox_mode = "read-only"` and `approval_policy = "never"`. Delegation uses `@cao-mcp-server`, which Codex launches outside the sandbox. Any `"*"` in `allowedTools` forces `--yolo` and discards the profile. |
| Planner | Codex (`codex`) — implemented | `codexProfile: orches_planner`, same sandbox floor, no profile-declared `mcpServers`; inherited tools are not ruled out. |
| Worker | OpenCode (`opencode_cli`) — profile written, not installed | Experimental CAO provider; permissions are install-time; MCP grants are per server, so a Worker cannot hold `send_message` without also holding `assign`; no runtime `--yolo` widening; no filesystem sandbox. |
| Reviewer | Codex (`codex`) — installed | Own `orches_reviewer` layer; shell sandbox tested, inherited MCP configuration not ruled out. |
| Planner (alternative) | Claude Code (`claude_code`) — not active | CAO offers hard tool enforcement and a `plan` permission mode. Documented as a future option only; it is not part of the current configuration. |

DeepSeek is the configured Worker model, not an architectural dependency. The
identifier, its verification status, and the two install blockers are recorded in
[model-routing.md](model-routing.md). Do not treat a catalog listing as proof
that a model is usable.

Provider-specific caveats that must remain visible:

- **OpenCode:** CAO 2.5.3 supports OpenCode **v1** only. It launches
  `opencode --agent … --model …`; OpenCode v2 rejects both flags at the root
  command and requires `mini --standalone`. The installed CLI is v2.3.0, so no
  Worker can launch until CAO is upgraded past 2.5.4 or an OpenCode v1 CLI is
  supplied. CAO also hardcodes the OpenCode config root to `~/.aws/opencode`
  with no override; on this host that is a 9p mount that cannot hold POSIX
  modes. First launch against a fresh CAO config directory may install plugin
  dependencies and take longer than later launches. A project-local
  `opencode.json` can override CAO's tool wiring.
- **Codex:** `--yolo` makes sandbox configuration inert. Supervisor, Planner and Reviewer
  opt out through `codexProfile`; interactive approval modes are unsuitable for
  unattended CAO terminals. A profile layer at
  `$CODEX_HOME/<name>.config.toml` is required; the legacy
  `[profiles.<name>]` table form in `config.toml` is rejected by Codex 0.167.0.
- **Claude Code (not active):** CAO defaults to bypassing permissions; a
  restricted `permissionMode` or tool allowlist would be required for a
  read-only role. No Claude profile exists.
- **tmux:** CAO requires tmux 3.3+. The active binary is tmux 3.7c at
  `~/.local/bin/tmux`; Ubuntu's 3.2a at `/usr/bin/tmux` is preserved and
  shadowed. Contexts with a restricted `PATH` can still select the old binary,
  so the doctor checks the active version and path.

## 12. Security invariants

The following are non-negotiable:

1. No credentials, tokens, or secret values in Git, prompts, logs, or run
   artifacts.
2. No `--yolo` or unrestricted allowlist for supervisor, planner, or reviewer.
3. No worker writes to `main`; no automatic merge or push to a protected
   branch.
4. No production credentials on the agent host.
5. No CAO API exposure beyond localhost without explicit authentication and
   network controls.
6. No task execution without an explicit operator authorization and, where
   applicable, paid-usage approval.
7. No trust in agent self-reports; verify with diffs, commands, and gate
   results.
8. No claim that a worktree provides security isolation.

## 13. Open decisions

Resolved in TASK 03:

- ~~whether to migrate CAO's data directory off the Windows 9p filesystem~~ —
  **resolved.** CAO's home is pinned to `~/.local/state/orches-agents/cao`
  (ext4, `0700`, owner-owned) through `CAO_HOME_DIR` in `scripts/cao-env.sh`, and
  the doctor enforces the pin.

Still unresolved:

- **Whether to upgrade CAO or supply an OpenCode v1 CLI.** CAO 2.5.3 cannot
  launch the installed OpenCode v2.3.0, and cannot relocate OpenCode's config
  root off the 9p mount. Both block the Worker. Resolution needs an operator
  decision; see
  [model-routing.md §5](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).
  TASK 06 selected a source commit for evaluation, not deployment; it still
  hardcodes the config root. See
  [compatibility-remediation-plan.md](compatibility-remediation-plan.md).
- How the Worker should fail when the free tier is rate-limited without any
  possibility of a paid fallback. The intended behavior is "stop and preserve
  state", but it is untested because no Worker has run.
- whether the supervisor uses CAO workflows, MCP calls, or a thin project
  script for task sequencing;
- run-manifest format and storage location;
- OS-level isolation for workers beyond Git worktrees. None exists today: a
  Worker with `execute_bash` has the operator's full filesystem and network
  access. Options are a container, a bubblewrap/systemd sandbox, or a
  Codex-based Worker with `sandbox_mode`;
- cost/usage data sources per provider.

Each decision must be recorded and verified before it becomes a dependency.
