# TASK 07B.3 — Controlled runtime assessment

**Decision: no-go; partial implementation.** A versioned runtime contract,
disposable layout, read-only assessment, fail-closed infrastructure gate, and
synthetic lifecycle fixture are implemented. **The candidate server was not
started and its health endpoint was not called.** The infrastructure command
does not yet contain a candidate-server launch backend; it cannot be made to
launch one by supplying a flag or synthetic evidence. `runtime_allowed` remains
false. No provider, MCP server, agent session or inference was launched.

**TASK 07B.3R update:** candidate startup is now inventoried from pinned
source, installed-file RECORD integrity and Python startup hooks are verified,
and one provider-free `cao-server` start → `/health` → shutdown ran inside a
private namespace with owned process and endpoint checks. Dependency security,
upstream provenance and all live AI controls remain unresolved, so the pilot is
still no-go. See [candidate-startup-hardening.md](candidate-startup-hardening.md).

**TASK 07B.4 update:** the candidate's tmux backend was exercised inside a
private namespace: one synthetic session was created, input/output verified, and
cleaned up. No provider or model was launched. See
[candidate-terminal-lifecycle.md](candidate-terminal-lifecycle.md).

## Run the assessment

From the project root:

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src
python3.13 -m orches_controller.runtime assess
python3.13 -m orches_controller.runtime prepare --name eval-01
python3.13 -m orches_controller.runtime infrastructure-smoke --name eval-01
python3.13 -m orches_controller.runtime fixture-smoke
python3.13 -m orches_controller.runtime candidate-health --name eval-02
```

`assess` is read-only and exits 1 because the live decision is no-go. It does
not start the candidate server or automatically run either isolation fixture.
Optionally, `assess --name <pilot>` checks a completed synthetic pilot's
current diff and local Reviewer-report consistency. Those same-user-writable
artifacts can be forged; their consistency is not human approval or proof of
live execution.

`prepare` creates a new, owner-only ext4 evaluation layout under ignored
`tmp/runtime-evaluation-07b3/<name>/`. The project-local location is used
instead of the suggested home-state directory to preserve the repository's
write boundary. It contains separate empty HOME, XDG config/data/cache,
`CAO_HOME_DIR`, `CODEX_HOME`, temporary, logs and tmux directories. The
environment is a proposed exact mapping, **not** a verified candidate process
environment. A layout name is never overwritten or reused automatically.

`infrastructure-smoke` is an explicit precondition check. It writes a sanitized
`logs/preflight-report.json` once, returns exit 1, and reports
`candidate_started: false` and `health: not_attempted`. A layout containing that
report is no longer pristine, so another attempt needs a new name. It performs
no session, terminal, profile, health or server operation. The concrete
blockers are:

1. Dependency versions match the inventory, but dependency wheel bytes,
   security review and system interpreter identity are not independently
   verified against trusted artifacts.
2. The candidate's API lifespan unconditionally discovers and runs setup for
   `cao.plugins` and starts a flow daemon. Five built-in event plugins are
   installed. The separate agent-plugin management switch does not disable
   this registry. A safe startup policy for those in-process plugins and
   scheduled/background behavior is not established.
3. A candidate-specific private mount/network namespace, loopback-only API,
   per-process actual environment inspection, unique tmux ownership and
   guaranteed separation from the active CAO runtime have not been built or
   verified.
4. Actual CAO process-tree ownership, health-response provenance, shutdown and
   post-stop endpoint denial are therefore unverified.

No caller-supplied value or passing mock can remove these blockers. A new
reviewed implementation is needed before candidate startup; there is no
fallback to the host network or active CAO home.

`candidate-health` is the only action that may start the pinned candidate
server. It refuses to run unless contract, identity, RECORD integrity,
interpreter hooks, startup policy, layout and namespace support all pass, then
performs one private-namespace health request and owned shutdown. It requires a
fresh, unused layout and writes evidence once. The current result is
`status: passed` for that infrastructure scope only, with `runtime_allowed`
still false.

`fixture-smoke` is explicitly **not CAO**. It starts one fixed Python stand-in
with a local Unix socket under an ignored temporary directory, verifies its
actual environment and owned process/session identity, makes one fixed
synthetic health request, stops that process group, checks its socket is
unreachable and preserves a sanitized report. Failure, timeout and cleanup
paths have synthetic tests. It neither exercises CAO HTTP nor proves that a
future CAO/tmux process tree is safe.

## Candidate identity and dependencies

Read-only checks matched the recorded official origin URL and exact clean
source commit `f31e6163042f23407c129ddeb9657168878fe31d`; the candidate wheel
SHA-256 is
`4691c0fc7c1351195b03a8b0fe20eb27c378272846e30a06db66a7707538a4be`.
The installed CAO and `cao_workflow` package files and selected distribution
metadata match that wheel. The venv Python resolves to the expected system
Python 3.13 path, and its named `cao-server` wrapper matches a locally measured
baseline. That wrapper baseline is not an independently attested upstream
artifact. The URL is recorded origin, not cryptographic provenance, and no
signature operation was performed.

All 118 installed distribution names and versions match the previously
recorded, hash-pinned requirements inventory. This is **metadata consistency**,
not proof of installed dependency bytes or vulnerability status. The evaluation
cache contains the project wheel but not all dependency wheels as `.whl`
files. There has been no new vulnerability scan; network-capable packages and
credential integrations in the inventory, including HTTP, MCP and keyring
dependencies, require review rather than assumptions of safety.

No `.pth` or candidate-venv `sitecustomize`/`usercustomize` hook was found. The
system Python's `sitecustomize.py` exists; a system-Python isolated check
loaded it, and its current target is a root-owned empty file. Its presence was
missed by the older venv-only hook check. The candidate venv's actual complete
startup chain and interpreter bytes were not independently attested and remain
unverified. The candidate Python was not started as part of this task's
infrastructure gate.

## Runtime contract and role integration

[`config/runtime-contract.json`](../config/runtime-contract.json) is validated
by exact canonical equality, including the digest of
[`config/agent-policy.json`](../config/agent-policy.json). Unknown fields,
changed model/effort, unrestricted grants or overrides, MCP/plugin weakening,
missing Reviewer layer, altered budgets and executable substitutions fail
closed. It records requirements, not a live enforcement boundary. The proposed
sequence is Planner → Worker → Reviewer, with at most three total calls, at
most one per role, no retries and no fallback; that is not authorization.

### Worker

The pinned candidate's inspected builder preserves
`opencode/deepseek-v4.1-flash-free#max` with the v2 Mini invocation, but this
does not demonstrate provider initialization. The installed OpenCode
executable was inspected as a dynamically linked Linux ELF; Node.js 22.23.4
is installed, but the complete OpenCode runtime/dependency layout is
unverified. Candidate source documents a possible first-run npm plugin
installation. CAO still computes the managed OpenCode config relative to HOME.
Native permission mapping additionally allows `skill` and `todowrite`.

Before real use, independently establish the exact binary and libraries,
offline first-run behavior, managed config, actual MCP/plugin inventory, scoped
shell/subprocess and workspace controls, provider authentication and restricted
egress, private CAO/tmux interaction, terminal behavior and owned shutdown.
Synthetic Worker mount and network tests do not verify a real OpenCode process.
The Worker remains uninstalled.

### Reviewer

The planned Reviewer needs a dedicated CODEX_HOME, named `orches_reviewer`
read-only layer, immutable review input, `gpt-6.1-terra` and `xhigh`. Synthetic
tests show a missing named layer may be tolerated, an empty MCP map does not
clear inherited servers, and CLI overrides can weaken the sandbox. CAO can
also project plugin MCP configuration. Reject missing layers, unauthorized
overrides and any unexpected effective MCP/plugin/hook/app/project/managed
configuration; file existence alone is not enough. Real authentication,
networking, process termination and effective configuration remain unverified.

## Human approval, stop and recovery

A future independent operator approval must bind the manifest, admission
policy and runtime-contract hashes; base and review revision/diff; exact
role sequence, providers, models and efforts; scope, quality gates and
per-role/total call limits; expiration, one-use ID and operator identity.
Atomic consumption, cancellation and replay protection are required.
`--mock-approval` is test-only and cannot provide this authority.

The fixture's SIGTERM/forced-stop logic targets only its own process group and
preserves its synthetic report. It has no tmux server. For the blocked
candidate check no server or endpoint exists to stop; do not kill unrelated
CAO or tmux processes. The active 2.5.3 database is neither migrated nor
rolled back. Inspect the retained evaluation evidence before any
operator-authorized deletion. A future live rollback must separately track and
stop only its own CAO, tmux and provider processes, prove endpoints unavailable,
and preserve uncommitted work.

First resolve and independently review the startup plugin/flow behavior,
dependency and interpreter provenance, a candidate-only filesystem/network
boundary and owned lifecycle. Only then consider a separately authorized
provider-free health test. Real provider initialization additionally requires
the Worker and Reviewer controls, credentials, egress, cost controls and
independent human approval above.

## TASK 07B.5R2 — Network isolation and controlled IPC

`network-smoke` runs one real synthetic Worker inside a private Linux network
namespace and verifies direct host-connect denial, descriptor isolation, one
approved IPC exchange through a trusted parent, unauthorized IPC denial, and
owned cleanup. It makes no model calls and does not start CAO.

```bash
python3.13 -m orches_controller.runtime network-smoke --name eval-net-01
```

## TASK 07B.6 — Offline OpenCode Worker preparation

`worker-preflight` hashes the local executable and inspects the project-owned
proposal without executing OpenCode. The measured digest is not independent
provenance; version, schema and effective CLI behavior remain unverified.

```bash
python3.13 -m orches_controller.runtime worker-preflight
```

### Verified findings

- Executable: `/home/cuong/.opencode/bin/opencode`, ELF x86-64,
  SHA-256 `2e0e4656521ca56e5ba16a00d48429958b8105b3fa6466710a4350e68759381f`.
- Version: `opencode v2.3.0`; Node.js 22.23.4 is installed.
- Non-interactive interfaces: `opencode run` and `opencode mini`; both accept
  `--model`; `mini` accepts `--agent`; global `--standalone` is available.
- Proposed project-owned configuration: `config/opencode-worker.json` records
  `opencode/deepseek-v4.1-flash-free#max`, `agent: build`, empty `mcp`
  and `plugin`, and intended `bash`, `task`, `webfetch` denials. The installed
  CLI schema and effective permissions have not been validated.

### Not verified / blockers

- Effective tool permissions, MCP/plugin/hook discovery at runtime, first-run
  initialization, provider transport, authentication and stop/interruption
  behavior are not established by offline help introspection.
- No provider egress adapter exists. The synthetic IPC channel is not an HTTP
  proxy and does not carry OpenCode provider traffic.
- Real authentication requires isolated operator provisioning.
- One-use human authorization is not implemented because no durable trusted
  signing key is available. Live authorization remains disabled.
- The in-memory authorization example does not atomically consume approvals,
  verify operator identity, or constitute a trusted authorization service.
- Cost enforcement needs a measured provider usage feed or a hard process/time
  stop; it is not yet implemented.

`runtime_allowed` remains `false` and `actual_model_calls` remains `0`.

## TASK 07B.6R — Offline controls and disclosure

An earlier `opencode debug config` inspection unexpectedly loaded personal
configuration. The operator should review their own session and diagnostic logs
for unintended disclosure; do not copy sensitive values into project reports.
Current preflight does not execute the CLI. Environment sanitization alone is
not filesystem or network isolation; any future CLI inspection requires a
verified hermetic boundary.

The SQLite offline approval ledger supports atomic one-use consumption,
revocation and durable replay detection. It has separate issuer and consumer
interfaces, but does not authenticate the operator or protect the database from
an untrusted caller. It is not connected to live execution and is not an
approval service. Database ownership, trusted issuance, independently verified
policy binding and recovery need review. Provider-request counting and enforced
termination are absent; a single CLI invocation can make multiple requests.

## TASK 07B.7 — Offline Worker contract

This task did not execute OpenCode, inspect personal AI configuration, or
make provider requests. The configured model string is
`opencode/deepseek-v4.1-flash-free#max`, with intended variant `max`. Its
presence is verified as project policy; whether the installed CLI accepts or
interprets `#max`, whether the provider advertises it, whether this operator
can access it, and whether any use is free are **not verified**. No fallback
is authorized.

| Evidence or requirement | Status and scope |
| --- | --- |
| Managed project policy | Verified statically: exact proposed keys, model and permission intent; duplicate keys and substitutions rejected |
| Installed CLI schema | Unverified: no independently identifiable version-matched authoritative schema was found in the project |
| Effective agent permissions | Unverified; a project-owned validator is not evidence of OpenCode enforcement |
| Filesystem and environment | Concrete future contract specified; actual OpenCode isolation and dependency mounts unverified |
| Process ownership | Blocked: a separate-session namespace launcher may exist before `Popen` returns its PID |
| Real provider transport, credentials, cost and approval | Blocked or unverified; synthetic IPC is not an HTTPS provider adapter |

The top-level `model`, `agent: build`, `permission.edit`, `permission.write`,
`permission.bash`, `permission.task`, and `permission.webfetch` are **proposed
fields**, not verified version-2.3.0 schema. Their application to the effective
agent is unknown. Whether `#max` belongs in a selector or uses a separate
variant setting is unknown. There is no evidence here that an empty `mcp`
object clears inherited servers, that an empty plugin list disables discovery,
or that project instructions, inherited layers or CLI flags cannot alter
security settings. Historical help and version observations are not current
schema or effective-configuration proof.

The offline command builder compares its proposed task, workspace, executable,
configuration, model, policy and budget bindings with a caller-supplied expected
specification. That expected specification must itself be independently
trusted. The emitted argv is an unexecuted sketch: its exact `run` and
`--standalone` combination has not been verified against the installed CLI.
The builder does not set a working directory or enforce permissions, process
ownership, network policy, request counts, cost, or approval.

The proposed hermetic contract is defined in
`src/orches_controller/runtime/worker_contract.py`: disposable HOME and XDG
directories, private temporary storage, one approved workspace mount, pinned
read-only executable and reviewed dependency mounts, read-only managed config,
private network namespace, fixed approved IPC, explicitly allowlisted file
descriptors and environment, no inherited plugins/MCP/hooks, scoped
operator-provisioned credentials, and independently verified descendant
supervision. It excludes personal OpenCode and Codex configuration, personal
credential stores, SSH and GnuPG homes, unrelated repositories, host CAO
sockets, and unrestricted internet. Validating this specification does not
create or verify any of those boundaries.

Real OpenCode execution remains blocked; `runtime_allowed` is false and
`actual_model_calls` is zero. The synthetic supervisor must not be treated as
proof that arbitrary OpenCode descendants can be terminated.

## TASK 07B.8 — Supervision investigation (partial)

The separate-session launcher race is reproduced using a real `unshare --fork`
launcher and a sleeping synthetic namespace child. A test-only witness reports
the launcher's host PID before the evaluation's delayed launch wrapper returns.
The existing outer deadline stops the evaluation, but the launcher remains in
its own session and process group; the test explicitly terminates that group.
The witness is not part of the production supervisor and does not fix the race.

In a separate real namespace experiment, when `unshare` inherits its parent's
group, the host-observed evaluation, launcher and namespace child have distinct
PIDs, launcher PPID equal to evaluation PID, and child PPID equal to launcher
PID. All three have the evaluation PID as PGID and SID. This establishes
inheritance for that cooperative fixture on this host, not for arbitrary
descendants. A separate synthetic child using `setsid()` enters another PGID
and SID, demonstrating the escape. The existing signal-escalation test also
confirms that a separate unrelated process remains alive.

No process-ownership fix has been deployed. Simply removing
`start_new_session=True` would invalidate the inner cleanup's assumption that
the launcher's PID identifies a separate group, and could not contain a
detaching descendant. `_stop_evaluation()` also stops looking as soon as the
direct child exits; it does not prove remaining group members are gone. The
controller's `os.fork()` after other threads may exist is another unresolved
startup risk. A fresh interpreter and an independently owned, non-escapable
process container should be reviewed alongside group lifetime and PID-reuse
protection, descendant cleanup, evidence persistence, and bounded reaping.
The cgroup v2 mount at `/sys/fs/cgroup/unified` is not writable by the current
user; no delegated cgroup was established or system setting changed. A
properly delegated cgroup is a candidate alternative, not a verified fix.

Deadlines and cleanup grace cannot guarantee an absolute wall-clock bound for
uninterruptible kernel operations, including synchronous process creation.
Forced termination also cannot supply the inner process's cleanup evidence.
Synthetic launcher ownership and untrusted OpenCode supervision remain blocked;
normal synthetic namespace acceptance is not proof of adversarial containment.

TASK 07B.9 selects **NO_SAFE_RUNTIME_AVAILABLE** based on read-only local
capability evidence; see [the process containment ADR](adr-07b9-process-containment.md).
This decision does not authorize a live Worker or change the existing
supervisor.

## TASK 07B.13 — Deployment readiness

[TASK 07B.13](07b13-deployment-readiness.md) defines the admission-time
measurement contract, the measurement-to-use race analysis, the deployment
prerequisite matrix, the environment comparison and the fail-closed acceptance
sequence for a future Worker. It changes no runtime decision and authorizes no
execution. `runtime_allowed` remains `false` and `actual_model_calls` remains
`0`.
