# Synthetic local pilot runbook

This is a **simulation**, not an AI capability demonstration or authorization
to launch CAO, Codex or OpenCode. It uses the existing admission controller,
fixed fixture content and a test-only synthetic authorization. There is no
live launch command. Every result has `runtime_allowed: false`.

## Run the synthetic workflow

Run from the project root with Python 3.13. Pick a new lowercase name for each
attempt: preparation never overwrites or removes a previous pilot. The harness
requires the project filesystem to be ext4. It creates an ignored repository
and synthetic, unauthenticated Reviewer configuration under
`tmp/local-pilot/<name>/`; the directory is not an OS security boundary.

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src
python3.13 -m orches_controller.pilot prepare --name demo-01
python3.13 -m orches_controller.pilot manifest --name demo-01
python3.13 -m orches_controller.pilot readiness --name demo-01
python3.13 -m orches_controller.pilot run --name demo-01 --mock-approval
python3.13 -m orches_controller.pilot report --name demo-01
```

`readiness` exits **1** by design: live security and authorization are blocked
even if admission and synthetic candidate-builder checks pass. `run` exits 0
only for a synthetic pass; it executes a fixed local Python unittest after
checking exact fixture files, and leaves the controlled diff in the disposable
repository. The `manifest` command displays the local repository path; the
completion report contains only fixed codes, revision and diff digest. The
report file is created once and cannot be overwritten by the harness. An
existing or interrupted pilot is never automatically reset. Prepare another
name. The base commit is `5af32f814f2ee46b35bb2ab7e2c9023bf1821fa6`.

To demonstrate rejection, prepare another name and omit the test-only
approval:

```bash
python3.13 -m orches_controller.pilot prepare --name demo-reject
python3.13 -m orches_controller.pilot run --name demo-reject
python3.13 -m orches_controller.pilot report --name demo-reject
```

The run exits 1 and does not apply the mock patch. The separate automated
quality-gate-failure test simulates a failing test process and confirms review
does not run.

## What is checked

The controller validates the Worker manifest and pinned policy; a synthetic
record binds the entire manifest and policy, base revision, provider, model,
scope and a simulated cap of three model calls. The Planner output and Worker
patch are fixed fixtures, not AI. The harness checks the exact base file set,
rejects symlinks and changed content, requires the known clean base revision,
applies only the two fixed file changes, checks exact resulting content, runs
the fixed unittest command, and records a SHA-256 of the Git diff. The mock
Reviewer approves only this already-validated fixture after the test passes;
it does not grant permission to merge. No model calls occur. A same-user
process could still tamper between checks and use; these checks are not an
adversarial filesystem sandbox.

Readiness checks the candidate identity, admission and clean synthetic revision.
It exercises the candidate's non-executing Worker and Reviewer builders in the
existing synthetic preflight, including the expected model, security profile,
grants and no baseline MCP injection. It checks the new, empty synthetic
Reviewer `CODEX_HOME` and named read-only layer against exact fixture contents.
No credentials are copied or inspected. These checks do **not** establish
effective runtime MCP, plugin, hook or app inventory, CAO environment delivery,
authentication, or actual Reviewer read-only enforcement.

The readiness command also attempts a synthetic `unshare` user/mount/network
namespace and chroot decoy probe if `/usr/bin/unshare` is available. It checks
workspace access, absence of a harmless outside decoy and a distinct network
namespace. It does not contact the CAO management API, test escape resistance,
or test provider egress. A successful decoy probe is **not** proof of a safe
sandbox. No sandbox is installed or configured. Shell-capable Workers require
separately designed and tested filesystem and network restrictions; a HOME or
worktree alone is not containment.

An optional, stronger but still synthetic-only namespace fixture is described in
[worker-runtime-isolation.md](worker-runtime-isolation.md). Run
`python3.13 -m orches_controller.pilot isolation-smoke --name demo-01` before
the mock patch, or add `--isolation-smoke` to `readiness`. It uses a fresh
pilot-owned fixture workspace, checks a separate network namespace against a
pilot-owned local listener, and does not launch a provider. It keeps diagnostics
under the ignored pilot directory. Live readiness remains blocked.

The separate [controlled runtime assessment](controlled-runtime-integration.md)
prepares a candidate-only layout and reports startup blockers. Its optional
process fixture is not a CAO server, and no actual CAO health test is enabled.

After a passing mock Worker run, the separate
[synthetic Reviewer fixture](reviewer-runtime-isolation.md) can be run with
`python3.13 -m orches_controller.pilot reviewer-smoke --name demo-01`, or via
`readiness --name demo-01 --reviewer-smoke`. It uses an independently copied,
read-only synthetic snapshot and does not invoke Codex inference. It does not
change the meaning of the earlier mock review or grant merge authorization.

The candidate Worker permission mapping also allows `skill` and `todowrite`.
Their effective implications and plugin contributions remain unresolved. A
network design must separately permit only the authorized inference transport
while denying access to CAO's local unauthenticated API and unrelated services.
An isolated network namespace with no egress is not sufficient for inference.

## Future operator approval and cost control

The synthetic record is not authenticated, expires neither by time nor
consumption, and can be created by any caller. It can **never** authorize live
execution. A future independently authenticated, operator-controlled approval
must bind the full manifest and policy digests, exact repository base and review
revisions, provider/model/effort for each stage, file scope and quality gates,
maximum total and per-role calls, expiry, one-use identifier and operator
identity. It must be atomically consumed and revalidated at launch; modified
inputs invalidate it. Agent-generated text must not create or approve it.

Recommend one Worker and at most three total calls (one Planner, one Worker,
one Reviewer), subject to a separate operator-approved budget and feasibility
check. Supervisor is not needed. Zero automatic retries; a rate limit stops the
run. Do not switch provider, model or account and do not fall back to paid
models. Actual calls, including paid Codex calls, require separate explicit
authorization and suitable cost limits.

## Stop and recovery

For this synthetic harness, interrupt the foreground command with Ctrl-C.
Inspect the pilot's fixed report, manifest and Git status before deciding what
to retain. An interrupted run may leave a partial patch and no report; never
reuse or automatically reset it. Prepare a new pilot name. Only the operator
may explicitly decide to remove a specific reviewed disposable directory; do
not delete unrelated `tmp` contents. No active CAO server or process is
started or stopped by these commands.

Before any live pilot, separately design and test a stop path that terminates
only pilot-owned processes, blocks further calls and retries, preserves audit
and work, revokes scoped credentials and restores the approved runtime state.
Verify recovery without affecting unrelated CAO/tmux processes. This procedure
is not implemented or proven for live agents.

## Live pilot prerequisites

An authorized first live pilot additionally requires: independently verified
and protected OS/API boundaries or explicit trusted-local risk acceptance;
separately authorized provider network access and credential provisioning;
independent effective Reviewer configuration/MCP/plugin isolation and
read-only enforcement; reviewed CAO compatibility and migration or an approved
alternative adapter; immutable artifacts, workspace, revisions and quality
gates; launch-boundary revalidation; independent human approval and bounded
costs; and a tested stop/rollback procedure. Candidate dependency integrity,
same-user tampering, the existing local CAO API and time-of-check/time-of-use
remain unresolved. The synthetic pass does not satisfy these conditions.
