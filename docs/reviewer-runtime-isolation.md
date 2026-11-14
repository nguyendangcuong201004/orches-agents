# Synthetic independent Reviewer isolation

**Status: synthetic only; live Reviewer blocked.** The fixed Python fixture is
not Codex, does not call CAO or a provider, and makes no model request. A mock
verdict is not an AI review or authority to approve a PR, push or merge.
`runtime_allowed` is always false.

## Run the fixture

From the project root, use a new pilot name:

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src
python3.13 -m orches_controller.pilot prepare --name reviewer-demo
python3.13 -m orches_controller.pilot run --name reviewer-demo --mock-approval
python3.13 -m orches_controller.pilot reviewer-smoke --name reviewer-demo
python3.13 -m orches_controller.pilot readiness --name reviewer-demo --reviewer-smoke
```

The mock Worker run must pass first. Reviewer smoke returns a sanitized report,
stores a copy under the ignored pilot's fresh `reviewer-*/reports/` directory,
and exits 0 only for a passing synthetic fixture. Readiness exits 1 because
live authorization and capabilities remain unverified. No existing pilot
report is overwritten. Missing evidence, modified source or snapshot, unknown
policy and setup errors block review. The Worker and Reviewer fixtures use
separate policies and separate workspaces.

## Evidence and snapshot

The controller checks the pilot manifest through existing admission logic,
requires the pinned base commit, exact changed file list and content, exact
Git diff SHA-256, and a passing synthetic unit-test report. The evidence record
includes the fixed task and criteria references, base revision, diff digest,
each reviewed file's SHA-256, synthetic quality-gate reference and the digest
of `config/reviewer-isolation-policy.json`. Source files must be regular,
single-link files; final components are opened with `O_NOFOLLOW` and checked
against the expected hashes. Symlinks, extra files and mismatches block.

The controller copies the fixed files into a separate owner-only snapshot; the
Reviewer never mounts the Worker's writable repository. Before confinement,
the fixed setup process copies and checks the snapshot bytes **again** into a
namespace-private tmpfs, then remounts it read-only. The fixture checks hashes
inside that mount, and the controller checks the source copy again afterwards.
Writes, creation, deletion and rename in the review mount are denied; a
separate tmpfs permits synthetic scratch writes.

The content-addressed diff and hashes identify this synthetic input, not an
authenticated approval. The original report, policy, source and host-side
snapshot are writable by the same user. A concurrent same-user adversary,
process injection, path substitution or kernel compromise is not excluded by
these checks. The private read-only mount is not proof that all possible races
or attacks have been eliminated. A real review needs independently protected
artifacts, evidence, approval and launch-boundary revalidation.

## Environment and Codex configuration

A new owner-only environment contains dedicated HOME, CODEX_HOME, XDG config,
data and cache directories. The synthetic Codex home contains only an empty
base `config.toml` and the `orches_reviewer.config.toml` read-only layer. It has
no authentication. The fixed fixture receives only the specified synthetic
HOME, CODEX_HOME, XDG, TMPDIR and empty PATH values. The environment is mounted
read-only; scratch is separate. The mounted inventory and file bytes are
checked inside the fixture. Unknown synthetic files, project configuration,
MCP servers, plugins, hooks, apps, tool grants, model/effort, flags and
delegation changes are rejected, not silently removed.

The installed Codex 0.167.0 help says `--profile NAME` layers
`$CODEX_HOME/NAME.config.toml` over the base and `-c` overrides config. An
isolated **non-inferencing** `codex mcp list --json` test with harmless fake
server declarations confirmed:

- a server in a base config remains present with an empty profile MCP map;
- a server declared in the selected layer is listed;
- selecting a missing layer did **not** make `mcp list` fail on this version;
- a `-c` override disabled the named synthetic server.

An isolated `codex sandbox` synthetic canary also showed the selected
read-only layer denying a workspace write and an explicit `-c` workspace-write
override allowing it. No server, model session or inference was started.
These narrow tests do not establish complete precedence or effective
model/effort, trusted-project, managed-policy, plugin, event-plugin, app or
hook discovery for a real launch. The policy rejects unexpected synthetic
project inputs; it does not enumerate every real Codex capability. In
particular, an empty MCP map is not a deny-all mechanism. The actual runtime
named-profile contract and effective live MCP/plugin inventory stay
unverified.

## OS boundary and lifecycle

The fixture reuses the Worker test's mount, capability-drop and process-stop
primitives, but uses a distinct Reviewer policy and child. It creates user,
mount, network and PID namespaces, a private tmpfs root and read-only snapshot
and environment mounts. It drops capabilities, sets no-new-privileges, applies
resource limits, clears inherited environment, closes inherited descriptors and
uses a three-second timeout. A fresh host-local listener has a successful
parent-side control and is unreachable in the synthetic network namespace.
An intentionally inheritable file and listener socket are confirmed closed.
No real CAO API is contacted.

The fixture tests approved reads; write, create, delete and rename denial;
outside-decoy/symlink denial; scratch writes; and the listener check. Failure,
signal, timeout, absent namespaces and cleanup errors remain blocked without
host fallback. Only owned process groups are stopped. Like the Worker fixture,
this is not an independently audited adversarial sandbox: no seccomp/cgroup
policy, hardened mount-source handles, full Unix-socket audit, or real Codex
dependencies are supplied. WSL namespace/mount support varies.

## Verdict and live requirements

The mock verdict is an exact validated structured fixture: task and criteria,
base and diff, complete/incomplete status, findings, evidence references,
unverified assumptions and `approved` or `blocked`. Missing evidence, invalid
revision and malformed verdicts are rejected or blocked. It records synthetic
checks only; the quality-gate report can be forged by the same user and is not
an independently authenticated execution record.

Live use requires an independent Codex adapter and operator approval; protected
revision/evidence and process inputs; separately provisioned authentication;
restricted provider egress that also denies CAO and unrelated local services;
effective MCP/plugin/hook/app inventory and trusted-project/managed config
verification; actual named-profile and model/effort enforcement; and a tested
real-process lifecycle. None is granted by this fixture.
