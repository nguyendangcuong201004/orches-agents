# Roadmap

Incremental implementation plan. Each phase has an explicit goal, deliverables,
and acceptance criteria. A phase is complete only when its criteria are
verified and the results are recorded accurately.

Status values: **Done**, **In progress**, **Planned**, **Blocked**.

## Personal trusted-local workflow (parallel track)

**Status:** Manual and autonomous modes are implemented. Autonomous publishing
is mock-verified; real GitHub publication has not been piloted.

This is a deliberately separate convenience path for one trusted operator. It
does not use CAO sessions, delegation, MCP, or the offline admission controller.
`scripts/personal.sh` provides `plan`, `approve`, `implement`, `review`,
`status`, `demo`, and separate autonomous commands. Manual real stages require
typed confirmation. The Worker uses a preserved Git worktree with shell denied
by default. Autonomous runs may publish a feature-branch PR only with explicit
authorization; neither mode merges. The deterministic demo and focused tests
pass. See [personal-workflow.md](personal-workflow.md) for pilot history and
limitations.

This track does not change the CAO phase status below and does not resolve the
Worker installation blockers. It is not a security sandbox.

## TASK 07A.2 — Guarded controller admission

**TASK 07B.3 update:** the [runtime assessment](controlled-runtime-integration.md)
adds a pinned contract, disposable layout and synthetic lifecycle test. The
candidate server remains unstarted because startup plugin/flow, dependency and
actual isolation prerequisites are unresolved; live operation is no-go.

**TASK 07B.3R update:** the candidate startup path is inventoried and one
provider-free CAO `/health` lifecycle is verified inside a private namespace
with owned shutdown. Live AI pilot remains blocked on dependency review,
provider egress, credentials, effective Worker/Reviewer controls and human
approval. See [candidate-startup-hardening.md](candidate-startup-hardening.md).

**TASK 07B.4 update:** the candidate's tmux backend was verified inside a
private namespace: synthetic session created, input/output confirmed, cleaned
up. No provider or model launched. Live AI pilot remains blocked. See
[candidate-terminal-lifecycle.md](candidate-terminal-lifecycle.md).

**TASK 07B.2 update:** the separate [synthetic Reviewer
fixture](reviewer-runtime-isolation.md) tests a hash-bound read-only snapshot,
independent synthetic configuration and no-egress process. Real Codex
authentication, effective capabilities and provider initialization remain
blocked. A later TASK 07B.3 requires a separate decision.

**TASK 07B.1 update:** an optional [synthetic Worker isolation
fixture](worker-runtime-isolation.md) tests a private mount tree, namespace
network denial and bounded process lifecycle. It is not an OpenCode runtime;
provider egress, credentials, Reviewer isolation and live authorization remain
blocked. TASK 07B.2 concerns the independent Reviewer boundary.

**TASK 07A.4 update:** a [synthetic local pilot](local-pilot-runbook.md) prepares
an isolated disposable test repository and exercises fixed mock stages with
the existing controller. It is not a live CAO integration; Worker and Reviewer
isolation, human approval and real runtime readiness remain blocked.

**TASK 07A.3 update:** the offline controller can inspect the pinned candidate
profile and non-executing command builders with synthetic inputs; the preview
does not establish effective runtime configuration or authorize a launch. See
[controller architecture](controller-architecture.md). Controlled Local Pilot
Preparation remains a later, separately authorized task.

**Status:** Offline implementation; runtime integration remains blocked.
The [controller](controller-architecture.md) validates strict manifests and
fixed role policy, produces sanitized dry-run decisions and uses mock-only
approval. It cannot launch agents or prove Reviewer effective isolation.
The recommended next task is **TASK 07B — Controlled Runtime Integration**,
only after OS/API isolation or an explicitly approved trusted-local pilot,
Reviewer isolation/authentication, compatibility and migration prerequisites
are satisfied. No migration or live provider testing is authorized here.

## Phase 01 — Foundation

**Status:** Done (verification recorded with the task report).

**Goal:** establish a clean, documented, provider-agnostic repository without
installing or running any AI orchestration.

**Deliverables:**

- Git repository initialized on `main`.
- `README.md`, `AGENTS.md`, and `docs/`.
- `scripts/doctor.sh` read-only diagnostics.
- `.gitignore` covering secrets, runtime state, caches, and logs.
- Environment and CAO capability audit.

**Acceptance criteria:**

- [x] Project root is `/home/cuong/projects/orches-agents`.
- [x] Git repository uses `main` as the default branch.
- [x] Documentation covers architecture, roadmap, setup, and agent rules.
- [x] Doctor script passes `bash -n`, runs without modifying the system, and
      reports PASS/WARN/FAIL with a non-zero exit when a blocker exists.
- [x] No credentials or secret values are read or written.
- [x] No packages are installed and no agent sessions are launched.
- [x] CAO architecture claims are traceable to official documentation or
      source, with limitations recorded.

**Known outcome:** tmux 3.2a is below CAO's 3.3+ requirement, default Python is
3.10.12 (mitigated by Python 3.13 and uv), and CAO is not installed. These are
inputs to Phase 02.

## Phase 02 — Install and Validate AWS CAO

**Status:** Done (2026-11-14). Verification recorded below.

**Goal:** install a pinned CAO version in an isolated user-level environment and
verify it runs locally without launching paid AI tasks.

**Work:**

1. Upgrade tmux to 3.3 or later using a reviewed, reversible method.
2. Install CAO as a `uv` tool with Python 3.13 (or another verified 3.11+
   interpreter). Do not change the system-wide Python.
3. Pin and record the exact CAO version and installation source.
4. Verify CLI discovery, server startup, health endpoint, and clean shutdown.
5. Re-run `scripts/doctor.sh` and record remaining warnings.
6. Document any deviation between the installed version and the audited docs.

**Acceptance criteria:**

- [x] `tmux -V` reports 3.3 or later.
- [x] `cao --help` and `cao-server` resolve to the intended installation.
- [x] The installed CAO version is recorded in `docs/setup.md`.
- [x] `cao-server` starts locally, `/health` responds on `localhost:9889`, and
      the server shuts down cleanly.
- [x] No provider agent is launched, no account is connected, and no paid AI
      request is made.
- [x] `bash scripts/doctor.sh` has no FAIL results; remaining WARN results are
      explained.
- [x] Provider authentication is still untouched and unexposed.

**Verification record (2026-11-14):**

- tmux **3.7c** at `~/.local/bin/tmux`, built from the official
  `tmux-3.7c.tar.gz` release. Ubuntu's `/usr/bin/tmux` 3.2a is preserved.
- CAO **2.5.3** installed with
  `uv tool install --python 3.13 "cli-agent-orchestrator==2.5.3"` into
  `~/.local/share/uv/tools/cli-agent-orchestrator`.
- `cao --help` and `cao-server --help` execute; the server help confirmed
  `--host` and `--port`.
- The server ran on `127.0.0.1:9889`, `/health` returned `status: ok` with the
  tmux backend, and `/` plus the packaged JS/CSS assets returned 200.
- Windows `curl.exe` reached `http://localhost:9889/health` through WSL2
  localhost forwarding. No graphical browser was opened.
- The server was stopped with `SIGTERM`; port 9889 was confirmed free.
- `bash scripts/doctor.sh`: **19 PASS, 1 WARN, 0 FAIL**, exit 0. The WARN is the
  intentionally unchanged system Python 3.10.12.
- No provider session, authentication flow, or paid model request occurred.

**Known limitations:** CAO 2.5.4 was available but not adopted (2.5.3 pin);
Web UI verification was HTTP-level only; `~/.aws` is a symlink to the Windows
filesystem, so CAO data permissions are `0777` rather than owner-only.

**Out of scope:** agent profiles, session creation, provider authentication,
and any coding task.

## Phase 03 — Agent Profiles and Provider Configuration

**Status:** In progress. TASK 03 configured and validated the Supervisor and
Planner. TASK 04 wrote and validated the Worker profile but could not install it:
two upstream limitations block it. TASK 05 installed the Reviewer; its runtime
MCP isolation and independent review remain unverified.

**Goal:** define least-privilege profiles for the Supervisor, Planner, Worker,
and Reviewer and validate them with the installed CAO version.

**TASK 03 — Configure Supervisor and Planner (done 2026-11-14):**

- Supervisor: Codex CLI, `role: supervisor`, `allowedTools` =
  `@cao-mcp-server`, `fs_read`, `fs_list`, named `codexProfile`.
- Planner: Codex CLI, project-defined `role: planner` (`fs_read`, `fs_list`),
  no `mcpServers`, its own named `codexProfile`.
- Both Codex layers set `sandbox_mode = "read-only"`,
  `approval_policy = "never"`, `web_search = "disabled"`.
- CAO home relocated to `~/.local/state/orches-agents/cao` (ext4, `0700`).
- Both profiles installed into the CAO agent store and validated.
- No Codex model request was made: every check used `debug models`,
  `debug prompt-input`, `mcp list`, or `sandbox`. One free OpenCode probe was
  attempted and returned HTTP 429 with no output. Model routing and verification
  status are recorded in [model-routing.md](model-routing.md).

**TASK 04 — Configure OpenCode Workers (done 2026-11-14, partially blocked):**

- Worker profile `profiles/worker.md`: provider `opencode_cli`, model
  `opencode/deepseek-v4.1-flash-free#max` (free tier, `max` variant),
  `allowedTools: fs_*, execute_bash`, no `mcpServers`.
- Validates with the installed CAO 2.5.3.
- Launch command inspected without starting a session: CAO passes
  `--model 'opencode/deepseek-v4.1-flash-free#max'` verbatim, so the variant is
  preserved. No inference request was made.
- Permission translation verified: `read`/`glob`/`grep`/`edit`/`write`/`bash`
  allowed; `task`, `question`, `webfetch`, `websearch`, `codesearch` denied.
- **Not installed.** Two upstream blockers, both recorded in
  [model-routing.md §5](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed):
  1. CAO 2.5.3 hardcodes OpenCode's config root to `~/.aws/opencode` with no
     override; that path is a 9p Windows mount with no POSIX modes, so runtime
     state cannot be owner-only.
  2. CAO 2.5.3 launches OpenCode v1 flags (`--agent`, `--model`); the installed
     OpenCode 2.3.0 is v2, whose root command rejects both and requires
     `mini --standalone`.
- `scripts/doctor.sh` gained Worker checks: model must keep the `-free` suffix
  and `#max` pin, no wildcard, no `@cao-mcp-server`, plus WARNs for both
  blockers. Each guard was negative-tested.

**TASK 05 — Independent Reviewer (configuration and sandbox tested):**

- Installed `profiles/reviewer.md` and `orches_reviewer`, with explicit model,
  `xhigh`, and `fs_read`/`fs_list`; no profile-declared MCP server.
- CAO validation and command inspection passed without inference. A sandbox
  probe read the repository, denied a write and denied a network socket.
- The [review contract](review-contract.md) binds verdicts to immutable
  revisions. Runtime independence and inherited MCP restrictions remain untested.

**TASK 06 — Compatibility and security preflight:** identified upstream v2
commit `f31e6163042f23407c129ddeb9657168878fe31d` for future evaluation;
it does not fix the hardcoded config root. Synthetic Codex tests confirmed
MCP inheritance. No upgrade, agent session or inference was performed.
Reviewer live use remains blocked. The options, migration gates and unresolved
decisions are in [compatibility-remediation-plan.md](compatibility-remediation-plan.md).

**Remaining work:**

1. Obtain operator approval and resolve both OpenCode blockers without changing
   the free model pin. Evaluate the candidate and runtime isolation separately.
2. Verify Reviewer runtime MCP isolation and separate-session independence.
3. Verify the delegation ceiling with the Worker and Reviewer installed.

**Historical recommendation:** TASK 07 — Implement Approved Compatibility
Remediation, only after the operator decides the unresolved security choices.

**Acceptance criteria:**

- [x] The Supervisor and Planner profiles validate with the installed CAO.
- [x] The Worker profile validates with the installed CAO version.
- [x] The Reviewer profile validates with the installed CAO version.
- [x] The Supervisor's Codex layer cannot be replaced by `--yolo`: no wildcard
      allowlist, and the built launch command uses `--profile`.
- [x] The Planner cannot write through Codex: read-only sandbox verified, and it
      declares no orchestration MCP servers.
- [ ] Supervisor delegation ceiling permits worker/reviewer profiles but not
      unrestricted tools.
- [x] Planner and Reviewer shell sandbox probes deny repository writes.
- [x] Reviewer avoids CAO's default `--yolo` and uses a read-only Codex sandbox.
- [x] No API keys, tokens, or auth files are committed.
- [x] The configured model identifiers appear in the providers' catalogs; the
      Worker model exists but is rate-limited (HTTP 429).
- [x] The Worker preserves the intended model and `max` variant in CAO's launch
      command, with no fallback model configured.
- [x] Profile behavior matrix is documented, including enforcement strength
      ([architecture.md §8.1](architecture.md#81-the-four-enforcement-layers-are-not-interchangeable)).
- [ ] The Worker is installed and launchable. Blocked; see
      [model-routing.md §5](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).

**Out of scope:** running real coding tasks.

**Known gaps:** no agent has executed a real turn, so terminal-state detection
and model behavior are unverified. The free Worker model returned HTTP 429
during a probe and was not retried. The Worker profile cannot be installed or
launched at all until the two upstream blockers are resolved; see
[model-routing.md](model-routing.md).

## Phase 04 — Supervisor / Planner / Worker Orchestration

**Status:** Planned.

**Goal:** execute one small, explicitly authorized task through the complete
supervisor → planner → worker path.

**Work:**

1. Start `cao-server` and launch the supervisor in this repository.
2. Give the Planner a bounded requirements document.
3. Validate the returned plan and task decomposition.
4. Assign one worker task and collect status, output, and commit evidence.
5. Record the session, terminal IDs, timings, and outcome.
6. Verify failure handling for at least one deliberately invalid task input.

**Acceptance criteria:**

- [ ] The supervisor can delegate to the Planner and a Worker using documented
      CAO tools.
- [ ] The Worker starts in the expected directory and receives only its scoped
      task.
- [ ] Task status transitions are observable and recorded.
- [ ] A failed or rejected task does not silently proceed.
- [ ] No automatic commit, push, or merge occurs.
- [ ] The run record contains no secrets.
- [ ] The operator explicitly approves any paid provider usage.

**Out of scope:** parallel workers, automated review gates, and pull requests.

## Phase 05 — Git Worktree Isolation and Quality Gates

**Status:** Planned.

**Goal:** run parallel, isolated implementations with deterministic gates and
bounded retries.

**Work:**

1. Adopt CAO's Phase 1 `use_worktree` support or an equivalent reviewed
   project wrapper.
2. Add gate scripts for tests, lint, type checking, and secret scanning,
   adapted to the actual language/tooling.
3. Define branch/commit conventions and ensure workers commit before teardown.
4. Implement a bounded retry loop with escalation.
5. Verify that `main` remains untouched by workers and that failed worktrees
   are recoverable.

**Acceptance criteria:**

- [ ] Two workers can edit disjoint scopes in separate worktrees without
      interfering.
- [ ] Each worker branch and commit is recorded before teardown.
- [ ] Uncommitted work is detected and reported before cleanup.
- [ ] Gates run against the committed revision, not worker claims.
- [ ] The retry limit is enforced; exhausted retries stop and escalate.
- [ ] No worker writes to `main`.
- [ ] Parallel writers with overlapping files are refused or serialized.

**Out of scope:** automated merges and production deployment.

## Phase 06 — Reviewer, Pull Requests, and Human Approval

**Status:** Planned.

**Goal:** add an independent read-only review and a human-controlled merge
workflow.

**Work:**

1. Generate a review bundle: diff, commits, gate output, task context.
2. Run the Codex Reviewer with a read-only sandbox.
3. Map the existing structured verdict contract to run states.
4. Route findings to the responsible worker within the retry budget.
5. Prepare a pull request only after the human approves the exact revision.
6. Require a human merge; record the approval and merge commit.

**Acceptance criteria:**

- [ ] The Reviewer cannot modify files or commit.
- [ ] A seeded defect is found in a controlled test review.
- [ ] Reviewer output is treated as untrusted data and validated.
- [ ] Review failure returns to the correct worker or stops the run.
- [ ] No pull request is opened without explicit approval.
- [ ] No merge is performed automatically.
- [ ] The approval is bound to a specific commit/diff, not a mutable branch.

**Out of scope:** auto-merge, release deployment, and production changes.

## Phase 07 — Observability and Cost Visibility

**Status:** Planned.

**Goal:** make runs auditable and provide honest usage/cost reporting.

**Work:**

1. Implement the run manifest and failure report.
2. Collect CAO terminal status, snapshots, and logs with redaction.
3. Add a local run summary view or report command.
4. Investigate per-provider usage data and label estimates clearly.
5. Define retention and cleanup rules for local artifacts.

**Acceptance criteria:**

- [ ] Every run has a machine-readable record with task, provider, commit,
      gate, review, and outcome fields.
- [ ] Failures point to the failing stage and relevant log excerpt.
- [ ] Logs and manifests contain no secrets or raw environment values.
- [ ] Cost figures are either authoritative or explicitly labeled estimates.
- [ ] Retention behavior is documented and does not delete unmerged work.

**Out of scope:** a hosted dashboard or multi-user telemetry service.

## Phase 08 — Hardening and Operations

**Status:** Planned.

**Goal:** make the workflow safe to operate repeatedly on a shared workstation.

**Work:**

1. Threat-model the host, providers, credentials, and network exposure.
2. Add OS-level isolation options for workers where feasible.
3. Add dependency pinning, secret scanning, and supply-chain checks.
4. Write runbooks for failure recovery, leaked secrets, and stuck sessions.
5. Add CI for repository checks that do not require paid AI calls.
6. Review CAO updates against pinned behavior and document migrations.

**Acceptance criteria:**

- [ ] Threat model and mitigations are documented.
- [ ] Secrets are scanned before commit/push.
- [ ] A leaked-credential runbook exists and follows rotate-first guidance.
- [ ] Stuck-session and worktree-recovery procedures are tested.
- [ ] CI runs deterministic checks without provider credentials.
- [ ] CAO upgrades are tested before adoption.

## Cross-phase rules

- No phase may enable automatic merging.
- No phase may expose the CAO API beyond localhost without explicit auth and
  network controls.
- No phase may commit credentials or local runtime state.
- Paid provider usage requires explicit operator authorization.
- Documentation and the doctor must be updated when prerequisites change.
- A phase is not complete because files exist; its acceptance criteria must be
  verified.

## TASK 07B.5R2 — Real process network isolation and controlled synthetic IPC

**Status: In progress.** Implements a real unprivileged Linux network namespace
for a synthetic Worker, direct host-connect denial, controlled Unix socketpair
IPC with strict schema, descriptor isolation, and owned cleanup. Adds
`network-smoke` command. `runtime_allowed` remains `false`.

## TASK 07B.6 — Offline OpenCode Worker preparation

**Status: In progress.** Adds IPC framing fixes and behavioral tests, offline
OpenCode 2.3.0 inspection, a proposed project-owned configuration recording the
intended model, a preliminary non-executing runtime specification, and
authorization experiments. Effective configuration, durable one-use approval,
and provider isolation are not verified. `runtime_allowed` remains `false`.
