# Guarded local controller — offline admission only

## Status and trust model

TASK 07A.2 implements a deterministic **simulation**, not an agent runner or a
production authorization service. The intended supported application entrypoint
is a trusted operator-controlled controller, not a model issuing CAO requests:

```text
Human -> Planner -> proposed plan -> human approval -> manifest
      -> trusted controller -> future CAO adapter -> Worker
      -> independent Reviewer -> human merge decision
```

Manifest validation, mock approval and a candidate **inspection-only** adapter
exist. No real approval store, execution adapter, Reviewer adapter, session creation, runtime verification,
provider authentication, task execution, merge gate or network control exists.
The optional Supervisor proposes actions; it is not an authority. AWS CAO
remains the intended session/terminal infrastructure, not an engine reimplemented
here. Independent review may require a separate provider execution adapter;
that adapter does not exist yet.

## Run the offline dry-run

The separately invoked [synthetic local pilot](local-pilot-runbook.md) exercises
fixed Planner, Worker and Reviewer fixtures in a disposable Git repository.
It adds no provider or CAO execution path; its mock approval is not human
authorization and its live readiness gate remains blocked.
An optional [synthetic isolation fixture](worker-runtime-isolation.md) uses
Linux namespaces and a private mount tree for a fixed local test program. It
does not create a provider execution adapter or authorize a live Worker.
The separate [synthetic Reviewer fixture](reviewer-runtime-isolation.md)
checks a hash-bound read-only snapshot and isolated configuration. Its mock
verdict does not establish live Codex capabilities or authorize a merge.
The [controlled runtime assessment](controlled-runtime-integration.md)
adds a pinned contract and disposable layout but blocks candidate server
The separate [candidate startup hardening](candidate-startup-hardening.md)
inventories the real lifespan and verifies one provider-free `/health` lifecycle
inside a private namespace. A healthy API is infrastructure evidence only; it
authorizes no agent, provider or model operation.

startup until its actual environment, startup plugins and lifecycle can be
contained. Its stand-in lifecycle test is not CAO.

From the project root, using Python 3.13 and only the standard library:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.13 -m orches_controller config/example-task.json --mock-approval
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.13 -m unittest discover -s tests/controller -v
```

The first command outputs deterministic JSON and exits 0 for a valid simulation.
Without `--mock-approval` it rejects and exits 1. The flag synthesizes approval
of the input as-is; **any caller can use it**, so it is not proof of human
approval, a real operator action, or permission to execute. Every result sets
`runtime_allowed` to `false`, including `accepted_dry_run`. A Reviewer result
also explicitly reports that its effective configuration is not verified.
Without `--preflight`, the program never invokes CAO, Codex, OpenCode, Git, a
shell, or a network. The optional preflight uses Git only to inspect the
candidate checkout and executes a candidate-venv Python inspection helper;
it does not invoke provider CLIs or a CAO server.

### Candidate preflight

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.13 -m orches_controller config/example-task.json --mock-approval --preflight
```

Preflight exits **1** whenever admission, candidate inspection or security
readiness is invalid or unverified. It currently always exits 1 because
runtime security is not verified; `admission_valid` and
`candidate_contract_verified` may nevertheless be true. Existing dry-run exit
semantics without `--preflight` are unchanged.

The adapter uses only `~/.local/state/orches-agents/candidate-07a`, the exact
source revision `f31e6163042f23407c129ddeb9657168878fe31d`, a clean checkout,
the recorded wheel SHA-256 and matching installed CAO package files. A `2.5.4`
version string alone is not accepted as identity. The candidate's dependencies,
system interpreter and the project code are trusted inputs, not fully verified
or OS-sandboxed. Same-user tampering and changes between inspection and use
remain possible. The private provider builder APIs are revision-specific
inspection interfaces, not a supported live integration contract.

Only after admission and identity checks does the parent invoke the candidate
Python with a fresh project-local temporary HOME, XDG, CAO and CODEX_HOME.
The helper uses candidate profile parsing, permission/delegation resolution,
plugin merge, and provider command builders without executing their output.
It blocks subprocess creation during inspection and emits only fixed booleans
and a native permission mapping, not commands or environment values. Worker v2
generation and missing-flag behavior are exercised against **mocked** probe
output, not the installed OpenCode binary. The candidate's computed managed
OpenCode path is checked relative to the synthetic HOME. Neither check proves
the real process, runtime path, plugin inventory, or effective configuration.

The preflight result separates `admission_valid`,
`candidate_contract_verified` (the inspected baseline only),
`configuration_verified`, `security_preflight_passed`, and `runtime_allowed`.
The last three remain false. Its preview hashes task ID, plan reference,
repository and quality-gate names rather than echoing potentially sensitive
input; revisions and pinned routing are shown. Working directory and intended
per-role HOME/XDG/CODEX_HOME remain planned and unverified, not validated
runtime paths. Hashes can still reveal equality or enable guessing.

The candidate Worker maps `fs_*` and `execute_bash` to read/write/edit/glob/
grep/bash, denies task/question/web tools, but also independently allows
`skill` and `todowrite`. The skill permission and actual plugin contributions
are unverified blockers, not evidence of safe isolation. A no-MCP candidate
Supervisor can no longer directly use CAO handoff/assign/workflow messaging.
The Reviewer remains blocked until its separate CODEX_HOME, effective
MCP/plugin inventory, read-only configuration and authentication can be
verified at the exact launch boundary.

## Manifest and policy

[`config/task-manifest.schema.json`](../config/task-manifest.schema.json) and
[`config/example-task.json`](../config/example-task.json) define the version 1
JSON shape. The controller's Python validation is authoritative and stricter
than the schema: it checks role policy, canonical paths and check identifiers,
strict JSON types, duplicate JSON keys, and all relationships. It accepts no
unknown keys. It does **not** read a repository, resolve a Git ref, inspect
symlinks, verify scope ownership, confirm check definitions exist, or establish
that an absolute repository path identifies an authorized repository. The full
lowercase 40- or 64-hex base revision is syntactically checked. Reviewer requests
also require a full `review_revision`; other roles must set it to `null`.

The manifest includes `task_id`, `approved_plan_ref`, `target_repository`,
`target_base_revision`, `review_revision`, `role`, `profile`,
`allowed_file_scope`, `required_checks`, `provider`, `model`, `reasoning`,
`security_profile`, `tool_grants`, `delegation_grants`, `mcp_servers`, `plugins`,
`execution_authorization`, `retry_limit`, and `previous_provider_error`.
Scope entries are normalized relative literal paths, not globs; checks are
identifiers, not commands. A future implementation must resolve both against
trusted definitions and enforce them independently. `approved_plan_ref` is a
reference supplied by the request, not evidence that a plan was approved.
`execution_authorization` must say `requested`; it is not an approval.
Retry limits are 0–3; a reported rate limit always stops this simulation rather
than selecting a fallback. A real adapter must independently observe failures,
not trust the request's claimed provider status.

[`config/agent-policy.json`](../config/agent-policy.json) defines the exact
per-role provider, model, profile, reasoning, security layer, grants and empty
MCP/plugin inventories; controller constants also pin the four routing tuples
so a changed policy alone cannot select a different model. `fs_*` is the
specific CAO filesystem vocabulary needed by the Worker, not the unrestricted
`*` grant. Lists must match policy exactly; a broad wildcard, new MCP server,
plugin, tool, launch flag, model or configuration override is rejected. The
delegation lists represent the **candidate's expected effective ceiling**, not
proof of an actual runtime limit or permission to initiate delegation. Policy
and controller code are trusted project inputs; a same-user process able to
change them can change the program. Their integrity is not protected by this
implementation.

For simulation the separate `MockApproval` binds SHA-256 digests of the complete
canonical manifest and policy plus the approved base revision. Changing scope,
checks, review revision, model, repository or policy invalidates an existing
mock record. The CLI's mock flag constructs that record from the same input,
so this is a test of binding, **not a trustworthy approval mechanism**. A
future implementation needs an independent operator-controlled approval record
or explicit trusted operator action, authenticated identity, immutable inputs,
revocation/replay handling, and atomic revalidation at launch. Its minimum
interface must independently attest the exact manifest and policy digests,
base and review revisions, operator identity, scope and expiration, and return
a verifiable, non-replayable decision; the agent cannot supply this attestation.
Never promote a
mock record to production authorization.

Output includes a plan containing only validated role/routing values, fixed
reason codes and hashes, not manifest text, paths, unknown keys, commands or
provider errors. Hashes can still reveal equality or enable
guessing of low-entropy inputs; protect audit records accordingly. An unknown
key produces `invalid_manifest_fields`; a paid model, including after a rate
limit, produces `unexpected_model` and `rate_limit_stop` when applicable.

## Supervisor and Reviewer proposals

The separately named, **uninstalled**
[`config/supervisor-controller-candidate.md`](../config/supervisor-controller-candidate.md)
removes the Supervisor's CAO MCP server and declares a read-only `delegateTools`
ceiling. The candidate's parser and resolver returned only `fs_read` and
`fs_list`; no live configuration or effective MCP inventory was verified.
The field is unsupported by active CAO 2.5.3. Without direct MCP, the AI
Supervisor cannot itself use CAO `assign`, `handoff`, workflow tools or its
usual MCP messaging; a future trusted controller would need a separately
reviewed CAO integration for those functions. The historical installed
`profiles/supervisor.md` still has direct MCP access and must not be mistaken
for this proposal.

The planned independent Reviewer adapter must use a separate controlled
`CODEX_HOME`, minimal read-only security configuration, pinned model/effort,
an immutable review revision and the structured
[review contract](review-contract.md). It must avoid inherited CAO and personal
plugins, servers, hooks and trusted-project overrides, and validate the
**effective** configuration at the exact launch boundary. Authentication must
be independently provisioned with separate operator approval. None of this is
implemented or established by an accepted simulation. Reviewer live operation
remains blocked.

## Security boundaries and remaining gates

1. **Application admission:** checks explicit simulated inputs only; it does
   not intercept direct CAO API calls or other launch methods.
2. **CAO MCP checks:** candidate delegation ceilings constrain applicable
   caller-identified paths but cannot turn a whole `@cao-mcp-server` grant
   into a role-specific grant. The installed 2.5.3 differs from the candidate.
3. **Provider controls:** Codex CAO tool restrictions are prompt-based;
   named sandbox configuration and effective MCP/plugin behavior must be
   independently verified. OpenCode shell execution has no equivalent sandbox.
4. **Filesystem/worktrees:** file scope is a declaration and worktrees reduce
   accidental overlap, not hostile reads, writes or network access.
5. **OS isolation:** HOME, virtual environments and process environment
   variables are not isolation from another process under the same user.
6. **Authentication/API:** CAO's local API may be unauthenticated and
   operator-equivalent. A same-user shell-capable Worker can bypass application
   policy if it can reach that API, credentials or other resources.

Before runtime integration, establish and test an appropriate OS/process and
API boundary, or explicitly restrict any separately approved pilot to trusted
local participants with operator awareness. Also resolve OpenCode v2
compatibility, dedicated HOME/XDG and tmux inheritance, independent Reviewer
configuration and authentication, exact launch-boundary verification,
candidate provenance/dependency review, controlled migration and separately
authorized real provider tests. These requirements are not satisfied by this
controller. No automatic migration, inference, fallback, PR or merge is enabled.

The first live pilot additionally needs an explicitly approved manifest and
independent operator authorization, a reviewed CAO adapter and immutable
artifacts, validated workspace/revision and check definitions, secret-safe
effective MCP/plugin and provider-policy inspection at launch, controlled
credentials and cost limits, and a tested stop/rollback procedure. A trusted
local pilot is an explicit risk acceptance, not equivalent to OS isolation.
