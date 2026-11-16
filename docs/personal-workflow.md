# Trusted-local personal workflow

This document describes the personal workflow that runs alongside the CAO
project. It is a **trusted-local convenience workflow**, not a security
sandbox, not a CAO session, and not a replacement for the offline admission
controller. It invokes the installed Codex and OpenCode CLIs directly for one
operator. The original manual mode requires an explicit confirmation before
every real model stage; a separate autonomous mode uses one scoped invocation.

The implementation is `src/orches_controller/personal.py`, with the
`scripts/personal.sh` wrapper. It uses only the Python standard library.

## Status

Implemented and verified with deterministic mock providers on 2026-11-15:

- `demo` runs the complete mock flow end to end in a disposable Git repository;
- focused tests cover the approval gate, plan tampering, diff tampering,
  dirty-repository refusal, controller-repository refusal, environment
  sanitization, bounded timeouts, command construction, and Worker permissions;
- no real Planner, Worker, or Reviewer request was made during implementation;
- the generated Markdown Worker agent was loaded by
  `opencode --standalone debug agents` without a model turn;
- the installed Codex security layers were inspected, not launched.

The recorded real pilots subsequently had different outcomes: the 2026-11-15
run completed planning and approval but its Worker failed; the 2026-11-16 run
completed the Worker and its approved review verdict was recovered offline
after verdict parsing failed. Neither outcome establishes general model
reliability. MVP-03 itself makes no real provider request.

The real-pilot commands below require the operator's explicit authorization.

### Autonomous mode development status

The separate `autonomous` CLI mode runs Planner → Worker → validation →
Reviewer. The direct CLI defaults to **stopping after review**; a new run can
explicitly authorize feature-branch commit, push and PR creation. It never merges
or repairs review findings. `/orches` uses a project policy; manual mode remains.
The deterministic mock pipeline and real adapter command construction are tested
without real provider requests. Autonomous real-provider behavior has not been
validated in an end-to-end pilot. Real GitHub publishing has not been exercised.

The deliberate `autonomous` invocation authorizes one exact task, repository,
base, literal file list, validation commands, worktree, branch and pinned
models. It does not create or impersonate a manual approval. The Planner must
return a bounded structured plan, acceptance criteria and indexes of configured
tests; a blocked, malformed or out-of-scope plan stops the run. Semantic
alignment with the original task still depends on the Planner and Reviewer;
this is not a formal proof that generated work satisfies the task.

Configure literal paths and exact validation argument vectors in a JSON file
outside the target repository, for example:

```json
{
  "allowed_paths": ["README.md", "orches_mock_change.md"],
  "validation_commands": [
    {"argv": ["/usr/bin/python3", "-m", "pytest", "-q"], "timeout_seconds": 120}
  ]
}
```

Then, for a deterministic provider-free run against a **different, clean Git
repository**, use:

```bash
scripts/personal.sh autonomous --repo /path/to/target --task /path/to/task.md \
  --config /path/to/autonomous.json --run-dir /path/to/new-run --mock
scripts/personal.sh autonomous-status --run-dir /path/to/new-run
scripts/personal.sh autonomous-resume --run-dir /path/to/new-run
```

The mock Worker creates `orches_mock_change.md` and, if present, modifies
`README.md`; both paths must be authorized. **Mock mode still runs the configured
validation commands for real.** Choose trusted commands appropriate to the
target, or use `{"argv": ["/usr/bin/true"], "timeout_seconds": 5}` for a
no-test demonstration. An absolute executable is required. Explicit shell
executables and recognized dependency-install commands are rejected; this is
not a comprehensive filter on what a test program can do. Tests, scripts and
their dependencies can execute arbitrary code, access the network, modify files,
and produce sensitive output with the operator's OS authority. The runner is
not a sandbox; configure commands only for trusted projects and do not use
commands that print secrets. Validation output is saved and sent to the Reviewer.

`--real` instead of `--mock` is a deliberate authorization for the pinned
Codex/OpenCode stages and may incur usage; no intermediate confirmation is
requested. Worker shell stays denied. The inherited-configuration limitations
below apply. No fallback is configured. The test suite does not invoke `--real`
providers.

To additionally authorize publication when starting a **new** run, append:

```text
--publish --github-repo OWNER/REPOSITORY --remote origin
```

The current clean checkout branch and commit are the authorized PR base. The
remote must have exactly one fetch URL and one push URL, both matching that
GitHub repository over HTTPS or SSH; Git URL rewrites are refused. A dedicated
`orches/personal-<run-name>` branch is the only push destination. The real
adapter checks GitHub authentication, repository identity, unchanged base,
applicable feature-branch rules, remote branch and existing PR before acting.
It refuses an unverifiable or protected branch, a failed test, a non-approved
review, changed evidence, or a changed worktree. It uses an isolated index and
the exact reviewed patch to construct and verify the commit tree; no Git hooks
are invoked. Existing manual runs and autonomous runs authorized with
`publication: none` cannot be upgraded to publish.

In `--mock --publish` mode, the commit is **real but local to the disposable
target repository**; push and PR creation use a persistent fake, make no network
requests and produce a clearly labeled fake PR URL. Never confuse the fixture
verdict or URL with a real review or PR. Real publishing may require GitHub CLI
authentication and Git transport credentials configured by the operator; the
controller's sanitized Git environment deliberately disables global Git config
and does not forward SSH agent variables. Some credential setups will therefore
not work without a separately reviewed configuration. GitHub API access to
branch rules must be available; failures stop rather than bypass verification.
Run a real pilot only after explicit operator authorization and independent
review of the implementation and target.

After that decision, an example real-pilot invocation is:

```bash
scripts/personal.sh autonomous --repo /path/to/clean-target \
  --task /path/to/task.md --config /path/to/autonomous.json \
  --run-dir /path/to/new-run --real --publish \
  --github-repo OWNER/REPOSITORY --remote origin
```

The task and command configuration must be prepared and inspected first. This
command can consume paid model usage and publish a real branch and PR; it was
not run during implementation.

The new run directory contains `authorization.json`, `autonomous.json`,
`task.md`, `plan.prompt.md`, `plan.json`, `worker.report.md`, `changes.patch`,
`validation.json`, `review.prompt.md`, `review.md`, and `events.log`. Published
runs also record `publication.json`; mock published runs have
`mock-github.json`. Real
provider logs and Worker configuration are also retained. Validation exit
statuses and output are bound to the reviewed diff; failure, timeout, changed
diff or unauthorized path stops before review. The review prompt contains the
exact task, plan, acceptance criteria, diff and validation evidence. Mock review
is a fixture and does not assess code quality.

The controller serializes its own autonomous run with a lock. Resume skips
completed stages, rechecks their evidence, and proceeds only at a clean stage
boundary. An interrupted or failed in-flight model or validation stage is **not retried** because
its external effects may be unknown; inspect the preserved artifacts and start
a new run after an explicit decision. Normal terminal interruption and SIGTERM
terminate an active provider or validation process group, but an abrupt
unhandleable termination (such as SIGKILL) can leave child processes running;
inspect and stop them manually before deciding what to do. No automatic
destructive cleanup occurs.
Publication resumes by inspecting the expected local commit, exact reviewed
tree, remote feature-branch SHA and matching PR before performing an action.
If a previously confirmed branch or PR disappears, or remote state is ambiguous,
it stops for manual inspection. If an attempted push or PR creation has an
uncertain result and the corresponding remote object is not found, resume does
not repeat that action automatically; inspect it manually. Pushes are never
forced. The local run lock does
not exclude independent Git or GitHub clients; races with those clients remain a
trusted-local limitation.
The local scope copies and hashes detect accidental or one-sided edits but are
not tamper-proof attestations against a user or process that can alter both.
Concurrent direct Git operations or unrelated tools are not covered by the
controller lock. The review verdict is not authorization to merge.
Git-ignored files are not part of the captured diff and are not checked against
the authorized path list.

## Why this path is separate from CAO

CAO 2.5.3 is the project's orchestration baseline, but its OpenCode provider is
blocked for this workstation: it hardcodes OpenCode's configuration root to a
Windows 9p mount and launches OpenCode v1 flags that the installed v2 CLI
rejects. This workflow therefore bypasses CAO deliberately for trusted-local
personal use. It does not modify CAO, its profiles, its home, or its engine, and
it does not make CAO sessions.

The constraints are narrower than CAO's target-state design:

- no Supervisor agent;
- no delegation, MCP server, plugin, callback, or session store;
- one Planner, one Worker, and one Reviewer stage per run;
- manual runs record artifacts and stop; autonomous runs publish only with
  explicit per-run authorization and never merge;
- in manual mode, every real model stage requires an interactive typed
  confirmation; autonomous mode uses the scoped invocation described above.

## Pinned routing

Routing comes from `src/orches_controller/controller.py` and is not configurable
per run:

| Stage | Provider | Model | Reasoning | Security layer |
| --- | --- | --- | --- | --- |
| Planner | Codex CLI | `gpt-6.1-terra` | `xhigh` | `$CODEX_HOME/orches_planner.config.toml` |
| Worker | OpenCode CLI | `opencode/deepseek-v4.1-flash-free#max` | `max` variant | generated per-run agent |
| Reviewer | Codex CLI | `gpt-6.1-terra` | `xhigh` | `$CODEX_HOME/orches_reviewer.config.toml` |

There is no fallback model. If a pinned model is unavailable, rate-limited, or
fails, the stage stops and reports it. The workflow does not retry onto a
different or paid model.

The installed Codex layers must still pin `sandbox_mode = "read-only"` and
`approval_policy = "never"`. The workflow checks those strings before a real
Planner or Reviewer call. To reinstall the layers:

```bash
bash scripts/cao-env.sh codex-install
```

## Commands

### OpenCode integration

The optional `/orches` command uses the same controller, not CAO or a second
workflow engine. Install it explicitly once, from this checkout:

```bash
python3 scripts/install-opencode-command.py
```

This creates `$XDG_CONFIG_HOME/opencode/commands/orches.md` (default
`~/.config/opencode/commands/orches.md`). It refuses to overwrite an existing
command. To explicitly upgrade a recognized, unmodified previous integration
or update its checkout path:

```bash
python3 scripts/install-opencode-command.py --upgrade
```

It refuses modified, unrelated, missing, or symlinked commands. Project commands
with the same name override global commands. OpenCode reloads command files;
use `/reload` if necessary.

#### OpenCode setup

The operator must create a trusted project-specific configuration **outside**
the target repository. From a clean, different target repository, run
`/path/to/orches-agents/scripts/orches-opencode.sh init` to print the exact
`Trusted project configuration` path. This also creates an unused request
directory; it does not run a model. Create the printed parent directory with
mode `0700` and the JSON file with mode `0600`, owned by the operator:

```json
{
  "repo": "/absolute/canonical/path/to/target",
  "publish": true,
  "github_repo": "OWNER/REPOSITORY",
  "remote": "origin",
  "allowed_paths": ["README.md", "orches_mock_change.md"],
  "validation_commands": [
    {"argv": ["/usr/bin/true"], "timeout_seconds": 5}
  ]
}
```

Replace every example with the operator's intended exact values. The path is
keyed to the canonical repository path and defaults under
`~/.local/state/orches-agents/autonomous-projects/`; it follows the parent of
`ORCHES_PERSONAL_RUN_ROOT` when that variable is deliberately set. The
directory and file must be owner-only; neither may be a symlink. The bridge
does not create or change the policy. Remote fetch and push URLs must both
exactly match the configured GitHub repository; see the direct CLI's publication
constraints above. `publish` must explicitly be `true`, including in mock mode.
The sample validation command is only a demonstration, not a meaningful test.
List literal paths and trusted exact commands; the model cannot add to them.
The same trusted-local caveats about test executables and permissions apply.

In OpenCode, in that clean target repository:

```text
/orches Implement JWT authentication with tests
/orches mock Demonstrate the mock fixture
/orches inspect /absolute/path/to/request/run
/orches manual Debug this feature
```

The first command authorizes **real** model calls and publication for one
bounded run; no intermediate stage confirmations are requested. The operator
alone reviews and merges. `mock` uses deterministic provider fixtures and fake
GitHub, but still makes a local commit and runs configured validation commands.
Mock requires the two fixture paths shown above. `manual` retains the earlier
plan, terminal approval, implement, and review gates, including for mock approval.
Task text is written through OpenCode's file tool, not shell interpolation.
The assistant is model-driven; verify the displayed task, mode and paths.

The command uses OpenCode v2's background shell tool and completion
notification, rather than relying on an indefinitely running foreground tool.
There is no daemon: one bounded controller process runs the pipeline and writes
`autonomous.json`, `events.log` and stage artifacts. Its background lifecycle,
notifications, permissions, and final presentation depend on the OpenCode
session and have not been verified with a real model turn. If the session ends
or notification is lost, use `/orches inspect <run-directory>` in a new session.
Inspection never resumes the run. For a deliberate safe-boundary continuation,
run the printed `resume` command after inspecting artifacts; interrupted or
failed provider stages and uncertain publishing actions are not replayed.
If the OpenCode client cannot reliably run a background call, the smallest
supported fallback is the printed autonomous bridge command in a separate
terminal, followed by `/orches inspect`. No manual approval token is created.
Provider-free tests verify the bridge and fake publisher, not the end-to-end
behavior of OpenCode's model-driven interface or a real provider or GitHub.
In an isolated provider-free check of the installed OpenCode v2.3.0 CLI,
`opencode --standalone api get /api/command` returned built-in commands but did
not list the installed global Markdown `/orches` command. This does not prove
whether every TUI configuration is affected, but discovery and one-chat
operation are **not verified** on this version. If `/orches` is absent, use the
terminal fallback above: run `init`, write the task to the printed file, run
the printed `autonomous` or `autonomous ... --mock` command, then use the
printed `inspect` bridge command directly. Do not assume upgrading the command
file fixes the OpenCode registry.

The outer OpenCode assistant can consume its own model requests, potentially
billable, in addition to Planner, Worker, and Reviewer requests. The Worker uses
a separate standalone OpenCode process with its own configuration and project
config disabled; it does not intentionally invoke this command. Machine-wide
configuration and repository instructions remain outside that guarantee, as
described below. Worker shell is denied by default. No fallback model is used;
autonomous mode publishes only with authorization, and the human alone merges.
Large artifacts may be truncated by OpenCode's tool-output limits; inspect the
saved files directly before approval or a Git decision.

For provider-free testing use a disposable target and mock mode. The mock
creates deterministic fixture changes, not a real implementation. Manual
bridge stages retain their interactive gates; the manual CLI retains its
Worker shell opt-in.

All commands run through the project wrapper so the source tree is on
`PYTHONPATH`:

```bash
scripts/personal.sh plan --repo PATH --task FILE [--run-dir DIR] [--dry-run]
scripts/personal.sh approve --run-dir DIR
scripts/personal.sh implement --run-dir DIR [--dry-run] [--allow-worker-shell]
scripts/personal.sh review --run-dir DIR [--dry-run]
scripts/personal.sh recover-review --run-dir DIR
scripts/personal.sh status --run-dir DIR
scripts/personal.sh demo [--cleanup]
```

`plan` refuses the `orches-agents` repository and any repository containing it.
Use a separate disposable or working repository. The target must be a
non-bare Git repository with a clean working tree, including untracked files.

`--run-dir` is optional for `plan`. If omitted, a timestamped run directory is
created under:

```text
~/.local/state/orches-agents/personal-runs
```

Override that location only deliberately with `ORCHES_PERSONAL_RUN_ROOT`. Run
directories must be outside the target repository and the controller
repository, and the run directory name must be a safe identifier.

## Run directory

Each run keeps all artifacts in one owner-only directory (mode `0700`; files
`0600`):

| Artifact | Meaning |
| --- | --- |
| `run.json` | Run state, mode, pinned inputs, stage status, digests |
| `task.md` | Exact task text used for planning and review |
| `plan.prompt.md` | Prompt sent to the Planner |
| `plan.md` | Planner output, hash-bound into the approval |
| `plan.approval.json` | Human approval of the exact task and plan |
| `worker.report.md` | Worker final report (self-report, not independent evidence) |
| `changes.status.txt` | NUL-normalized `git status` for the worktree |
| `changes.patch` | Exact `--binary` diff of tracked and untracked changes |
| `review.prompt.md` | Prompt sent to the Reviewer, including the exact diff |
| `review.md` | Reviewer report and final verdict |
| `events.log` | Local workflow events |
| `logs/*.out`, `logs/*.err` | Provider stdout/stderr for real stages |
| `worktree/` | Preserved Git worktree with the implementation |
| `opencode-xdg/` | Isolated OpenCode configuration and generated agent |

The controller never deletes the worktree. On failure, inspect it before
deciding what to do. Starting a new run is the supported way to retry; a run
with a failed implementation stage cannot be restarted in place. A review that
failed only during verdict parsing may instead be recovered offline as described
below.

## Approval gates

The workflow prints the action and asks for an exact token in a terminal:

| Stage | Token |
| --- | --- |
| Planner real request | `run-planner` |
| Plan approval | `approve-plan` |
| Worker real request | `run-worker` |
| Worker shell access | `allow-shell` (only with `--allow-worker-shell`) |
| Reviewer real request | `run-reviewer` |

`approve` binds the exact plan text, task digest, run id, and mode. Editing
`plan.md` after approval invalidates it. `implement` also rechecks that the
target HEAD, branch, and clean status still match planning. Any mismatch stops
the run.

Dry-run stages use deterministic mocks and do not ask for model-stage
confirmations. The plan approval gate still exists; the demo records a clearly
labeled fixture approval internally, while a manual dry-run uses `approve` in a
terminal.

## Worktree and diff contract

`implement` creates:

```text
<run>/worktree
```

on branch:

```text
orches/personal-<run-id>
```

from the planned base commit. It does not switch the target repository's
branch, does not modify its working tree, and does not create a commit. The
controller explicitly rejects a Worker that changes the worktree `HEAD`.

The diff is captured as:

1. `git diff --binary <base>` for tracked changes; plus
2. `git diff --no-index --binary /dev/null <path>` for every untracked,
   non-ignored file.

The saved `changes.patch` is the exact byte sequence hashed into `run.json`.
`review` recaptures the worktree and refuses to review if the current diff no
longer matches the saved digest. A review verdict covers only that digest and
base commit.

## Worker permissions and isolation

The Worker runs through OpenCode v2 in the dedicated worktree with an isolated
configuration root. The generated Markdown agent has these properties:

- pinned model `opencode/deepseek-v4.1-flash-free#max`;
- shell **denied** by default; `--allow-worker-shell` changes the permission to
  allow and also requires the separate `allow-shell` confirmation;
- read, glob, grep, and edit inside the worktree;
- `external_directory`, subagents, skills, questions, Code Mode execution, web
  fetch, and web search denied;
- reads and edits of `.env`, `.env.*`, `*.pem`, and `*.key` denied, with
  `.env.example` allowed;
- no MCP server, plugin, or automatic approval (`--auto` is never passed).

OpenCode is launched with:

```text
--standalone --agent <unique-id> --model opencode/deepseek-v4.1-flash-free#max
--format default --archived --title orches-personal-<run-id>
```

`OPENCODE_DISABLE_PROJECT_CONFIG=true` suppresses repository configuration and
`OPENCODE_DISABLE_CLAUDE_CODE=true` suppresses Claude compatibility files.
`OPENCODE_DISABLE_AUTOUPDATE=true` and the isolated config also disable update
checks and sharing. These controls reduce accidental inheritance; they do not
make the Worker a sandbox.

The prompt is stored in the Markdown agent body, not in a JSON configuration
string. OpenCode expands `{env:...}` and `{file:...}` references in
configuration values, so keeping model-generated plan text out of JSON prevents
a plan from expanding environment or file contents into its own prompt.

### What remains outside the boundary

- The Worker is not OS-contained. A shell-enabled Worker can read the
  operator's files and reach the network with the operator's authority.
- Codex reads its normal authentication store. The workflow does not forward
  API keys, cloud credentials, SSH agents, or unrelated environment variables,
  but the provider CLI's own auth files remain available to it.
- Codex layers are layered on the user's base Codex configuration. Inherited
  user configuration, MCP servers, plugins, or hooks are not independently
  proven absent.
- OpenCode still loads machine-wide `/etc/opencode` configuration if present,
  and repository instructions such as `AGENTS.md` remain part of the context.
  Project OpenCode configuration is disabled, but this is not a complete
  content-isolation guarantee.
- Permission rules gate tools; they do not enforce a kernel boundary. Model
  output and repository content are untrusted.
- The worktree isolates changes from the main checkout, not access between
  processes.

Do not describe this workflow as contained, sandboxed, or safe for untrusted
repositories. Use it only with repositories and task text the operator trusts.

## Reviewer

`review` builds a read-only Codex prompt containing the exact task, approved
plan, Worker self-report, review contract, and captured diff. The Reviewer runs
in the worktree with the pinned `orches_reviewer` layer and read-only sandbox.
It must return the fields in `docs/review-contract.md`, including a final
verdict of `approved`, `changes_requested`, or `blocked`.

The controller checks that a valid verdict is present and records the verdict
and report digest. It does not fix findings, merge, or reinterpret a verdict as
permission to merge. In manual mode the human makes the separate commit, push,
and pull-request decision; autonomous publication requires explicit authorization.

### Offline recovery after verdict parsing failure

If the provider exited successfully but the controller failed to parse its
saved verdict, inspect `review.md`, then run:

```bash
scripts/personal.sh recover-review --run-dir DIR
```

This command makes **no provider request** and does not rewrite `review.md` or
the worktree. It verifies the recorded parsing failure, zero exit status and
absence of timeout, report digest and size, approved plan and task, base commit,
saved diff, and current worktree. It also checks that the saved review prompt
contains the matching task, plan, base, and exact diff. New review attempts save
a prompt digest before the provider call; recovery verifies it when present.
Older runs, including the first pilot, have no saved prompt digest, so the
remaining prompt content cannot be independently authenticated. The run state
and saved evidence are trusted-local records, not tamper-proof attestations.

Recovery rejects unknown or conflicting verdicts and changed evidence. On
success it records the verdict and marks the review complete in `run.json`, and
appends an event; it does not authorize a merge. Other failures, including
provider failures or timeouts, are not eligible.

## Deterministic demo

```bash
scripts/personal.sh demo
```

The demo creates a disposable Git repository, plans with the mock Planner,
records a fixture approval, implements with the mock Worker in a separate
worktree, captures the diff, reviews with the mock Reviewer, and checks:

- the target repository remains clean and on `main`;
- the target commit count is unchanged;
- only the worktree contains the change;
- the diff includes the new file and the modified README;
- the approval binds the exact plan;
- all expected artifacts exist;
- the mock verdict is `approved`.

It prints the disposable root and keeps the artifacts by default. Add
`--cleanup` to remove that tree after the checks. The demo makes no model
request and runs no shell command from a provider.

## Real pilot

These commands make real model requests and may incur usage. Run them only
after explicit authorization, in a disposable or backed-up repository, from an
interactive terminal.

```bash
# 1. Create a task file outside the target repository.
cat > /tmp/personal-task.md <<'EOF'
# Task
Add a small documented function and its focused test. Do not commit, push,
merge, or open a pull request.
EOF

# 2. Plan (real Codex, read-only; asks for run-planner).
scripts/personal.sh plan \
  --repo /path/to/your/repository \
  --task /tmp/personal-task.md

# 3. Inspect the plan and approval artifacts.
scripts/personal.sh status --run-dir ~/.local/state/orches-agents/personal-runs/<run-id>
less ~/.local/state/orches-agents/personal-runs/<run-id>/plan.md

# 4. Approve the exact plan (asks for approve-plan).
scripts/personal.sh approve --run-dir ~/.local/state/orches-agents/personal-runs/<run-id>

# 5. Implement without shell access (asks for run-worker).
scripts/personal.sh implement --run-dir ~/.local/state/orches-agents/personal-runs/<run-id>

#    Or, only if the task needs tests and you accept the risk:
# scripts/personal.sh implement --run-dir ... --allow-worker-shell
#    This asks for allow-shell and then run-worker.

# 6. Inspect the worktree and exact diff before reviewing.
scripts/personal.sh status --run-dir ~/.local/state/orches-agents/personal-runs/<run-id>
git -C ~/.local/state/orches-agents/personal-runs/<run-id>/worktree status --short
less ~/.local/state/orches-agents/personal-runs/<run-id>/changes.patch

# 7. Review the exact captured diff (asks for run-reviewer).
scripts/personal.sh review --run-dir ~/.local/state/orches-agents/personal-runs/<run-id>

# 8. Decide yourself whether to commit, push, or open a pull request.
```

For a no-model rehearsal, add `--dry-run` to `plan`, `implement`, and
`review`. Use `scripts/personal.sh demo` for the automatic end-to-end check.

## CLI compatibility notes

Verified against the installed CLIs on 2026-11-15:

- **Codex 0.167.0** supports `codex exec --profile`, `--sandbox read-only`,
  `--model`, `-c key=value`, `--ephemeral`, `--json`, `-o FILE`, `-C DIR`, and
  `-` for stdin. The workflow uses those flags and does not use `--yolo` or
  `--dangerously-bypass-approvals-and-sandbox`.
- **OpenCode v2.3.0** supports `run --standalone --agent`, `--model` with the
  `provider/model#variant` form, `--format default`, `--archived`, and
  `--title`. The workflow does not use `--auto`.
- OpenCode v2 discovers Markdown agents under the isolated global config root
  (`$OPENCODE_CONFIG_DIR/agents/<id>.md`). This was checked with
  `opencode --standalone debug agents`, which loads agents without a model
  turn. The JSON `agents` form is also documented, but the Markdown body avoids
  configuration-string substitution of task and plan text.
- OpenCode agent IDs and permission rules are accepted in the generated
  Markdown frontmatter. The `#max` model variant resolves to provider
  `opencode`, model `deepseek-v4.1-flash-free`, variant `max`.
- CAO 2.5.3's OpenCode provider remains blocked and is not used by this
  workflow. See [model-routing.md](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).

## Failure behavior

- A missing executable, missing Codex layer, invalid timeout, dirty target,
  changed HEAD or branch, changed plan, failed stage, nonzero provider exit,
  timeout, empty diff, invalid review verdict, or digest mismatch stops the run
  with a controlled error and exit status `2`.
- Provider subprocesses run in their own process group. On timeout the group is
  terminated, then killed if it does not exit.
- The worktree and all captured artifacts remain for inspection. The controller
  does not remove or reset them.
- Manual runs never commit, push or create a PR. Autonomous runs do so only
  with explicit publication authorization and a successful review. Neither mode
  merges, uses `sudo`, installs packages, or changes system configuration.

## Verification commands

```bash
bash -n scripts/personal.sh
PYTHONPATH=src python3 -m pytest tests/personal -q
PYTHONPATH=src python3 -m pytest tests -q
git diff --check
scripts/personal.sh demo --cleanup
```

The full suite passed with `296 passed, 2 skipped`; the focused personal-workflow
suite passed with `29 passed`. The demo and focused checks are deterministic and
make no provider request.
