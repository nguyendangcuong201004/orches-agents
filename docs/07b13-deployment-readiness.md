# TASK 07B.13 — Trusted admission measurement and deployment readiness

**Status: planning complete; live execution remains blocked.**
**Decisions preserved: `NO_SAFE_RUNTIME_AVAILABLE`, `NO_TRUSTED_ISSUER_AVAILABLE`.**
`runtime_allowed: false` · `actual_model_calls: 0` · no provider, credential or
agent session was used.

This document defines what a future trusted controller must independently
measure before admitting a Worker, why the current offline checks are not those
measurements, how measurement-to-use substitution is prevented, what must exist
before deployment, which environment path is practical, and the fail-closed
sequence that must precede the first real inference. It implements nothing and
authorizes nothing. The separate process-containment decision remains
[`NO_SAFE_RUNTIME_AVAILABLE`](adr-07b9-process-containment.md); the issuer
decision remains [`NO_TRUSTED_ISSUER_AVAILABLE`](adr-07b11-trusted-issuer.md).

## 1. Current architecture status

The following capabilities are complete only within their stated offline or
synthetic scope. None is a live admission boundary.

| Capability | Evidence | Establishes | Does not establish |
| --- | --- | --- | --- |
| Synthetic namespace IPC | [`provider-network-isolation.md`](provider-network-isolation.md), `runtime/network.py` | A real namespace denies direct host egress; a fixed parent-owned IPC path works | A provider transport, real OpenCode containment or an HTTPS proxy |
| Offline OpenCode project policy | `runtime/worker_config.py`, `config/opencode-worker.json` | A closed project-owned permission and plugin proposal | Installed CLI schema, effective permissions or inherited configuration |
| Offline Worker runtime contract | `runtime/worker_runtime.py`, `runtime/worker_contract.py` | An immutable binding shape and a static hermetic requirements list | Any mount, cgroup, UID, network or credential enforcement |
| Immutable approval request v2 | `runtime/approval_contract.py` | A frozen, strict, canonical request with explicit network, authentication and Git fields | Operator identity, a real signature, trusted time or durable state |
| Fixture ledger replay/concurrency | `runtime/authorization_ledger.py`, `tests/runtime/test_authorization_ledger.py` | Atomic one-use transitions in a test SQLite database | Rollback resistance, database protection or a live approval service |
| Trusted issuer assessment | [`adr-07b11-trusted-issuer.md`](adr-07b11-trusted-issuer.md) | Threat model, state machine and anti-rollback requirements | Any issuer, key, anchor or trusted clock |
| Canonical execution-intent reconciliation | `runtime/offline_workflow.py`, `tests/runtime/test_execution_intent.py` | Consistency among supplied manifest, policy, contract, spec, approval and review fixtures | Independent measurement of any field |
| Provider-free fixed workflow | `tests/runtime/test_execution_intent.py` | Planner → Worker → Reviewer fixture agreement with zero process launches | Live execution, real review, provider transport or model behavior |

All v2 inputs are caller-supplied: the manifest text, the policy and runtime
contract mappings, the `WorkerRuntimeSpec`, the authorization, the fixture key,
the ledger state, the clock value, the Worker result and the review report. The
offline workflow proves mutual consistency of those inputs. It does not prove
that any input describes the real workspace, executable, configuration,
operator or ledger.

### Inconsistencies to resolve before a live contract

These are real contradictions or ambiguities in the current offline material.
They are not fixed by this task because fixing them would change a contract
outside TASK 07B.13.

1. **Worker permission intent is split.** `config/agent-policy.json` and
   `profiles/worker.md` grant `execute_bash`; `config/opencode-worker.json`
   sets `permission.bash = "deny"`. CAO's translation and OpenCode's effective
   merge are not verified, so the Worker could have a shell or not. Resolve the
   intended policy and prove it effective before stage 5.
2. **The v2 Git policy is read-only.** `ApprovalRequest` v2 requires
   `git_operations == ("read",)`, while the project's intended Worker performs
   implementation work and may need a private branch and commit. A write task
   needs a new explicit versioned intent; `commit` must not be inferred or
   silently added.
3. **Managed configuration is not a byte digest.** `WorkerRuntimeSpec` calls the
   field `managed_config_sha256`, but `worker_preflight.build_worker_spec` and
   `worker_runtime.build_worker_command` hash the parsed canonical object, not
   the file bytes. The v2 request binds the same object digest. File
   substitution between parsing and CLI use is therefore not covered.
4. **The legacy authorization is more permissive than v2.**
   `worker_runtime.AuthorizationRecord` accepts any `request_budget >= 1`,
   while `ApprovalRequest` v2 requires exactly `1`. The legacy record has no
   network, authentication, Git or tool bindings. It must not be used as a live
   approval path.
5. **The Worker command is an unexecuted sketch.** `build_worker_command`
   emits `opencode run --standalone --model … --agent build -- …`; the
   documented v2 CLI path is `opencode mini --standalone --agent … --model …`.
   The exact accepted combination and argument order are unverified. The builder
   also uses a fixed host path for the OpenCode executable, which will differ in
   any isolated environment.
6. **Revision width is inconsistent.** `ApprovalRequest` and
   `WorkerRuntimeSpec` require a 40-hex revision; the task-manifest schema
   accepts 40 or 64. A SHA-256 Git repository would not fit the approval
   contract without a versioned change.
7. **No network-policy artifact exists.** `network_policy_digest` is an opaque
   64-hex input. Nothing derives it from a ruleset, route table, proxy
   configuration or kernel state.

## 2. What makes a measurement trusted

A trusted measurement is not merely a value the controller can parse. It must
be:

- **independently sourced** — read from actual state, not copied from the
  request, the Worker or an agent-written file;
- **handle-bound** — the measured object is held by a file descriptor, mount,
  cgroup or signed ledger record, so it cannot change unnoticed before use;
- **fresh** — measured at admission and re-verified immediately before launch;
- **authorized** — the operator approved the exact digest and its semantics;
- **bound** — included in the signed canonical execution intent;
- **fail-closed** — missing, unreadable, ambiguous or mismatched state rejects
  admission; there is no default or fallback.

### Measurement phases

| Phase | Actor | Action | Trust condition |
| --- | --- | --- | --- |
| P0 | Planner/Worker/Reviewer | Proposes manifest, request, diff or verdict | Always untrusted |
| P1 | Trusted controller | Reads actual inputs, computes digests, compares with the authorized intent; issuer/ledger consumes | Only if the controller and ledger are protected from agents |
| P2 | Trusted supervisor | Re-verifies held handles and bindings immediately before `exec` | Only if the supervisor has a separate identity and owned container |
| P3 | Kernel | Enforces cgroup, mount, network, UID and descriptor boundaries | Only if the OS boundary is intact and correctly configured |
| P4 | Provider transport | Pins model, counts actual requests, stops on mismatch or budget | Only if the transport is protected and credentials are scoped |
| P5 | Independent Reviewer | Binds a verdict to the exact immutable artifact | Only if the Reviewer is independent of Worker and controller |

**Rule:** a digest supplied by an agent is a proposal. It becomes a measurement
only when the controller recomputes it from state the controller independently
holds. Paths, Git revision strings, JSON identity claims and config text are
not proof of the objects they name.

## 3. Admission-time measurement table

The tables below cover every field required for a trusted admission. Table 3.1
defines the source, time, authority and v2 binding. Table 3.2 defines
substitution detection and what the repository actually implements.

### 3.1 Source, phase, authority and binding

| # | Field | Trusted source and measurement time | Authority | ApprovalRequest v2 binding |
| --- | --- | --- | --- | --- |
| 1 | Workspace filesystem identity | Controller opens the root with a held directory FD (`openat2` no-symlink/no-magic-link resolution where probed, `O_DIRECTORY|O_NOFOLLOW`) and records device, inode, mount ID, filesystem type and canonical path. P1; re-fstat the same FD at P2. | Controller measures; operator approves; supervisor pins the FD or bind mount. | `workspace_identity` is a path string only; no device, inode or mount ID. |
| 2 | Workspace revision | Trusted Git binary or direct read of `.git/HEAD` through held FDs, with hooks and fsmonitor disabled; resolve the commit and verify the object exists. P1; re-read at P2. | Controller measures; operator approves; supervisor makes `.git` read-only for read tasks. | `workspace_revision` (40 hex). |
| 3 | Workspace content state | Recursive manifest of names, types, modes, symlink targets and file SHA-256 from a held FD, or a proven clean tree at the approved revision. P1; recheck at P2 when the task is read-only. | Controller measures; operator approves; Reviewer verifies the resulting diff. | **Not bound.** v2 has no content digest or clean-state field. |
| 4 | Task manifest digest | Read the exact manifest bytes from a protected path through a held FD, with size bound, duplicate-key and unknown-field rejection; hash those bytes and parse the same bytes. P1. | Controller measures; operator approves; issuer signs. | `manifest_digest`. |
| 5 | Runtime contract digest | Read the installed contract and admission policy from a read-only bundle, canonicalize, hash and verify against a pinned constant or signature. P1. | Controller measures; operator or issuer approves; repository author defines the expected value. | `runtime_contract_digest`, `runtime_policy_digest`. |
| 6 | Network policy digest | Compile the approved policy into an enforceable ruleset (allowlisted provider endpoint, DNS/IP pin, proxy, deny direct egress); hash the canonical policy and measure the applied namespace, routes, DNS and ruleset generation. P1/P2. | Operator sets policy; controller compiles and measures; supervisor enforces. | `network_policy_digest` (opaque 64 hex). |
| 7 | Executable identity and verified bytes | Open the executable with `O_PATH|O_NOFOLLOW|O_CLOEXEC`, reopen it read-only through the held handle and hash the bytes; record device, inode, size and provenance, and keep the handle or a read-only bind mount. Exec that inode at P3; verify `/proc/<pid>/exe` and its digest after exec. Also measure the loader, Node and native dependency closure. P1/P2/P3. | Controller measures; provenance source and operator approve; supervisor enforces exec identity. | `executable_identity` (path) and `executable_digest`. |
| 8 | Managed configuration bytes | Read the exact effective configuration files from a read-only mount, hash raw bytes, validate schema and allowlist, resolve includes, and keep the FD. Bind the exact files into the P3 mount namespace; observe effective resolved configuration if a safe introspection exists. P1/P2/P3. | Controller measures; operator approves; supervisor enforces read-only mounts. | `managed_config_digest`. |
| 9 | Effective model and reasoning variant | Observe the resolved configuration in a hermetic, no-network CLI probe and the provider response's model metadata; the transport pins one model and variant. P2/P4. | Controller observes; operator approves; transport enforces. | `provider`, `model`, `variant`. |
| 10 | Effective tool permissions | Observe the effective configured permission set and run synthetic denial probes for write, read, exec, network, subagent and plugin access. Bind the observed set, not the declared set. P2/P4. | Controller observes; operator approves; OS and supervisor enforce. | `tool_permissions` (sorted tuple). |
| 11 | Git operation restrictions | Measure `.git` mount mode, `GIT_*` environment, hooks, fsmonitor, aliases, filters and remote credentials; for read tasks make `.git` read-only; for write tasks use a private disposable branch and no remote credentials; audit refs after execution. P1/P2/P4. | Operator approves; controller configures; supervisor/OS enforce; Reviewer audits. | `git_operations` (v2 requires exactly `("read",)`). |
| 12 | Authentication scope | Issuer records a credential handle ID; the transport measures a non-secret credential fingerprint, provider account and scope; the controller compares with the approved scope. Credential is injected only at transport. P1/P2/P4. | Issuer/operator own scope; transport enforces; controller verifies. | `authentication_scope` (label only). |
| 13 | Approval identity and expiration | Authenticated operator action at a trusted interface; issuer signs a unique authorization bound to the request digest with key ID, algorithm, issuance and expiry; ledger holds durable state; trusted clock and independent anchor are consulted. P1. | Issuer authenticates; ledger consumes; trusted clock supplies time; controller verifies; operator affirms. | Separate `OperatorAuthorization` plus `expires_at` in the request. |
| 14 | Request budget | Provider transport counts actual HTTP requests, not CLI invocations, and binds every request to the admission ID; ledger and controller read the count. P1/P4. | Transport enforces; ledger records; operator approves. | `request_budget` (v2 requires exactly `1`). |
| 15 | Retry and fallback policy | Transport is configured with one model, one account, no retry and no fallback; a second request or alternate model is denied before it leaves the transport. P2/P4. | Operator approves; controller configures; transport enforces; ledger records. | `retry_policy` and `fallback_policy` (both `"none"`). |

### 3.2 Substitution detection and current implementation

| # | Field | Substitution detection | Implemented now | Gap and required change |
| --- | --- | --- | --- | --- |
| 1 | Workspace identity | Re-fstat the held FD at P2; compare device, inode and mount ID; reject path re-resolution, mount crossing or a changed filesystem. | **Declarative** — path syntax and normalization only in `ApprovalRequest` and `WorkerRuntimeSpec`. | Held directory FD, `openat2`, mount-ID measurement and a v3 identity binding. |
| 2 | Workspace revision | Re-read HEAD from the held repository FD at P2; compare the commit; reject a moved ref; bind review to the resulting commit. | **Declarative** for the Worker; **local static** only for the CAO candidate source in `preflight._candidate_identity`. | Target-workspace measurement; no current check that the workspace HEAD equals the approved revision. |
| 3 | Workspace content | Pre/post digest; immutable base plus writable overlay or disposable worktree; any unexpected change outside the overlay stops the run; review binds the final diff. | **None** for the target workspace. The Reviewer fixture hashes only a fixed synthetic snapshot. | v3 content digest or clean-tree requirement; immutable base/overlay design. |
| 4 | Manifest digest | Hash the exact bytes that were parsed; re-read at P2; a different manifest needs a new signed request. | **Offline consistency** — `controller.digest` of a caller-supplied parsed object; `offline_workflow` compares fields. | Byte-level trusted read from a protected path; no canonical-object versus raw-byte ambiguity. |
| 5 | Runtime contract | Exact canonical equality with a compiled expected value; signature or provenance; read-only bundle; any edit changes the digest and blocks admission. | **Offline consistency** — `contract.valid_contract` exact equality and `load_contract` reads the project file. | Signature/provenance, read-only install, and a binding to the actual admission policy. |
| 6 | Network policy | Compare the applied ruleset, namespace ID, interface set, routes, DNS and proxy configuration with the approved policy; reject any fallback path. | **Synthetic fixture** — `network.py` and namespace tests; **declarative** `network_policy_digest`. | A real policy compiler, applied-state measurement and a provider transport. |
| 7 | Executable | FD-bound exec, read-only mount, post-exec `/proc/<pid>/exe` device/inode/digest, and a pinned dependency closure. | **Local static** — `worker_preflight._executable_identity` rejects symlinks and hashes bytes; `build_worker_command` uses a path. | Launch binding, dependency closure, provenance and post-exec identity proof. |
| 8 | Managed configuration | Inode, size and raw-byte hash at P2; read-only file mount; deny config-directory writes; resolve and measure every include. | **Local static** — `worker_config.validate_managed_config` and a canonical-object digest. | Raw-byte digest, effective inheritance, read-only mount and include closure. |
| 9 | Model and variant | Provider response metadata must match; the transport rejects a different model or account; there is no alternate path. | **Declarative** — pinned constants and exact equality in `ApprovalRequest`, `WorkerRuntimeSpec` and `reconcile`. | CLI interpretation of `#max`, effective variant and provider-side confirmation. |
| 10 | Tool permissions | Exact observed-set equality; OS denial probes; any extra permission stops before inference; the OS, not the model, enforces the critical denials. | **Declarative** — the project config and manifest; the policy is contradictory (`execute_bash` versus `bash: deny`). | A single intended policy and proof of the effective set. |
| 11 | Git operations | Mount mode, environment allowlist, absence of remote credentials, hook/config audit, and post-run ref audit; no push/merge path. | **Declarative** — v2 requires `("read",)`; no enforcement. | Per-task write policy or read-only workflow; OS-level `.git` control. |
| 12 | Authentication scope | Transport rejects a credential fingerprint or account that differs from the approved scope; the agent cannot read the credential. | **Declarative** — `authentication_scope` is an opaque label. | Real scoped credential, transport injection and fingerprint measurement. |
| 13 | Approval identity/expiry | Signature over the canonical request; unique ID; one-time consumption; revocation; trusted time; anchor version; stale-state rejection. | **Synthetic fixture** — HMAC with a caller key, caller-supplied `now`, caller-supplied state and a rollbackable SQLite ledger. | Real issuer, protected key, trust policy, trusted clock, durable anchor and recovery protocol. |
| 14 | Request budget | Transport denies the second actual request; every request carries the admission ID; the count is durable and audited. | **Declarative** — v2 requires `1`; no counter or transport. | Real request counting at the provider boundary. |
| 15 | Retry/fallback | A second attempt requires a new admission; the transport has one model/account and rejects alternates. | **Declarative** — v2 requires `"none"`; no enforcement. | Transport policy, model pin and no alternate credentials. |

No row is enforced for a live Worker. The **synthetic fixture** rows exercise
real mechanisms only for fixed test inputs, not for OpenCode.

### 3.3 Required v3 contract changes

Before a live admission, a versioned successor to v2 must add or clarify:

- a workspace identity that includes device, inode and mount ID, or a
  controller-held handle digest;
- a workspace content digest or an explicit clean-snapshot requirement;
- raw-byte versus canonical-object semantics for manifest and managed
  configuration digests, and the effective configuration include closure;
- an approval envelope with issuer ID, key ID, algorithm, policy version,
  issuance/expiry and a unique nonce;
- the credential fingerprint or credential handle and the request-accounting
  binding;
- the applied network ruleset digest and generation;
- the executable dependency closure and provenance evidence;
- an explicit per-task Git policy that distinguishes read-only from a private
  write branch, instead of silently widening the current `("read",)`.

A v3 change is routing/contract work, not part of this planning task.

## 4. Measurement-to-use races

A hash is a statement about bytes at one moment. It does not freeze the object.
The repository currently performs hashes and equality checks; it does not
prevent the measured object from changing before a later path-based use.

The minimum prevention pattern is:

1. **Immutable snapshot** — the approved digest names a content-addressed
   snapshot or a disposable worktree base, not a mutable path.
2. **Read-only mount** — the kernel denies write to the base, executable,
   configuration and dependency mounts inside a private mount namespace.
3. **Trusted handle** — the controller holds an FD or mount for the object and
   uses handle-relative operations; it never re-resolves a path at launch.
4. **Verified launch boundary** — cgroup membership is established before
   `exec`; the environment, descriptors, capabilities, mounts and network are
   fixed by the supervisor; the agent is released only after the post-exec
   identity check passes.

A Worker that must edit files cannot have a read-only workspace. The correct
pattern is an immutable base plus a writable overlay or disposable worktree:
the admission binds the base, expected writes are confined to the overlay, and
the Reviewer binds the resulting diff. A read-only workspace is appropriate
only for read-only tasks such as the current synthetic workflow.

### 4.1 Race analysis

| Race | Why a pre-launch hash is insufficient | Required OS/kernel enforcement | Offline Python checks | Current state |
| --- | --- | --- | --- | --- |
| Executable substitution | `exec` re-resolves the path; the file or its loader/Node dependencies can be replaced after the hash. | `fexecve` from a verified inode or a read-only bind mount; pin the dependency closure; verify `/proc/<pid>/exe` device/inode after exec; deny writes to executable directories. | Hash, device/inode, dependency file hashes, post-exec `/proc` check. | `worker_preflight` hashes the path only; no launch binding or dependency measurement. |
| Workspace file mutation | The agent or a same-UID process can write after the digest; a writer must write by design. | Immutable base snapshot plus writable overlay; read-only bind mount for non-writers; post-run diff against the base; no host path outside the overlay. | Recursive digest, mode/symlink inventory, `git diff` and status. | No target-workspace measurement; the Reviewer fixture hashes a fixed synthetic snapshot only. |
| Git HEAD changes | `HEAD` and refs are files; a branch name is mutable; a commit can move after measurement. | `.git` read-only for read tasks; private disposable worktree and branch for write tasks; no remote credentials; post-run ref audit. | `rev-parse` with hooks/fsmonitor disabled, direct `HEAD`/ref read, status check. | Only the CAO candidate source and fixed pilot fixture repositories are checked for HEAD and cleanliness; no target Worker workspace is. |
| Symlink replacement | A path can resolve to a different target between check and use; a symlinked parent can escape the workspace. | `openat2` with `RESOLVE_NO_SYMLINKS|RESOLVE_BENEATH|RESOLVE_NO_MAGICLINKS`, `O_NOFOLLOW`, directory FDs, private mount namespace. | `lstat`/`readlink`, reject symlinks, path normalization. | Path-string normalization only. |
| Configuration replacement | The CLI may read the file later, merge other layers, or follow includes that were not measured. | Bind-mount exact files read-only; control `HOME`, XDG and project directories; deny config writes; measure the include closure; observe effective config. | Raw-byte hash, inode/size check, schema/allowlist validation. | Static project policy; installed schema and inheritance are unverified. |
| Environment-variable injection | Inherited environment can change config roots, auth, proxy, loader and Git behavior; a shell can pass more variables to children. | Start from an empty environment with an explicit allowlist; `execve` with exactly that environment; verify `/proc/<pid>/environ`; `no_new_privs`; disable host interop and shared mounts. | Build and compare the exact environment; reject unexpected keys. | The hermetic contract is static; synthetic launchers use fixed environments. |
| Unexpected inherited descriptors | A CAO socket, agent socket, credential file or host endpoint can leak into the Worker. | `close_range(3, ~0, CLOEXEC)` or a `/proc/self/fd` sweep before exec; duplicate only the allowlisted IPC; `O_CLOEXEC` on every opened file; verify `/proc/<pid>/fd`. | `close_fds=True` and post-launch descriptor listing. | Synthetic launchers use `close_fds`; no live Worker or inherited-socket audit. |
| Runtime permission overrides | CLI flags, project instructions, config merges or environment can widen permissions after the declared policy. | Exact argv from the trusted launcher; no caller-supplied flags; read-only config; OS denies network, writes outside the overlay, and unapproved process creation; seccomp/Landlock where the kernel supports it. | Validate argv/config, reject `--yolo` and equivalent flags, run denial probes. | Static validators; contradictory permission sources; no live effective set. |

### 4.2 What Python can and cannot do

**Python can, offline or as detection:** canonicalize JSON, hash bytes from a
held FD, compare digests, construct an exact argv and environment, reject
symlinks by path, inspect `/proc/<pid>` after launch, and write bounded
evidence.

**Python cannot, without kernel or separate-identity enforcement:** freeze a
file after hashing, prevent a same-UID process from replacing it, prevent path
re-resolution, contain a `setsid()` or double-fork descendant, enforce a mount
or network boundary, protect a credential from the agent's UID, guarantee that
a `Popen`-reported PID is the only process it created, or count provider
requests without a transport.

The kernel/OS must provide namespaces, cgroup membership and delegation,
read-only mounts, separate UIDs, descriptor controls (`close_range`,
`O_CLOEXEC`), safe path resolution, `pidfd`, and a network boundary. `seccomp`
and Landlock can add defense in depth where the kernel and ABI are actually
probed; neither substitutes for process ownership or a separate identity.

### 4.3 Minimum trusted launch sequence

1. The controller completes P1 measurements and the issuer commits a one-time
   admission decision.
2. The supervisor provisions or validates an exclusive owned process container
   and records its identity before any untrusted code runs.
3. The supervisor enters the child into that container and proves membership
   through the container, not a post-launch PID list.
4. The supervisor builds the private mount namespace: immutable base, writable
   overlay, read-only executable/config/dependency mounts, disposable
   HOME/XDG/TMP, no host shares.
5. It opens all launch inputs through held FDs, fixes the exact environment and
   argv, closes every descriptor except the allowlist, drops capabilities, sets
   `no_new_privs`, and applies the network boundary.
6. It execs the verified inode, then verifies `/proc/<pid>/exe` device/inode,
   environment, descriptors, cgroup membership, mount namespace and network
   namespace.
7. Only after all checks pass does it release the Worker gate. A mismatch at
   any point kills the owned container; it never falls back to a host path.
8. The transport counts requests; the supervisor stops on budget or policy
   violation; cleanup verifies an empty container and preserves evidence.

## 5. Remaining trust boundaries

| Boundary | Why it remains | Minimum control | Current state |
| --- | --- | --- | --- |
| Host, hypervisor and firmware | A guest cannot protect itself from a compromised host or hypervisor. | Operator-controlled hardware; patched hypervisor; no untrusted host workloads; documented trust assumption. | Trusted by assumption; not assessed. |
| Windows host and WSL2 (Option A) | 9p mounts, `/mnt/*`, WSL interop and the shared kernel expose host paths and Windows executables. | Do not use WSL2 as the security boundary; use a VM or dedicated Linux host; disable interop and shared mounts. | Current host is WSL2; unsuitable for a live Worker boundary. |
| Guest kernel and container runtime | A kernel or runtime escape defeats every guest control. | Pinned patched kernel; minimal runtime; no privileged containers; probe and document the exact version. | Not provisioned. |
| Trusted controller code | A compromised controller can approve anything and misreport evidence. | Pinned/reviewed code, read-only install, separate UID, measured startup, no agent-writable policy. | Same-UID Python; not measured at startup. |
| Issuer and ledger code | The issuer authenticates the human and the ledger owns one-time state. | Separate protected service, reviewed code, protected keys, independent audit. | No issuer or live ledger. |
| Operator authentication and display | An agent-controlled terminal or a forged prompt can impersonate approval. | Trusted console/SSH session, hardware-backed authentication, exact canonical request display. | Not established. |
| Key custody | A stolen signing key forges approvals. | Private key under the issuer UID or a hardware signer; no key in the repository or agent environment; rotation/revocation. | No key exists. |
| Trusted time | Expiry and revocation depend on a clock the Worker cannot move. | Monitored NTP/chrony, skew and backward-jump detection, persisted last accepted time. | Caller-supplied `now` only. |
| Anti-rollback anchor | A restored database can replay consumed approvals. | Independent high-water mark or external ledger; recovery protocol; stale state fails closed. | SQLite fixture is rollbackable. |
| Provider and transport | Model output, rate limits, model metadata and TLS termination are outside the controller. | Allowlisted endpoint, TLS verification, pinned model, scoped credential, request counting, no fallback. | No transport or credential. |
| OpenCode, Node and dependencies | A compromised CLI, runtime, plugin or dependency can bypass declared permissions. | Provenance, pinned bytes, read-only install, dependency closure, plugin/MCP denial, hermetic startup. | Local hash only; version/schema unverified. |
| Reviewer and Codex configuration | Same-host or same-provider review can be influenced; inherited MCP can widen access. | Separate UID/HOME, read-only snapshot, no inherited MCP, exact artifact binding, untrusted verdict validation. | Installed and sandbox-tested; independence unverified. |
| Git remote and credentials | A push or merge is an external side effect that file permissions may not stop if credentials exist. | No remote credentials in the Worker; protected branch; human approval of exact commit; no automatic PR/merge. | Declarative policy only. |
| Logs, backups and snapshots | Evidence can be forged, deleted or rolled back with the state it describes. | Append-only or independently anchored audit; verified backups; no secret values in logs. | Fixture reports only; no live audit. |
| Human review | A human can approve a misleading digest or skip verification. | Exact request display, independent review, separation of approval and merge, documented stop authority. | No live approval process. |

The controller and issuer code are themselves trust boundaries. Pinning and
measuring the Worker while running an unmeasured controller would only move the
weak point.

## 6. Deployment options

Two practical paths were evaluated. Neither is provisioned or authorized here.
Option A is evaluated as the existing WSL2 workstation configured with a
delegated subtree and separate UIDs, because that is the only local controlled
Linux environment currently available.

| Criterion | Option A: local controlled Linux environment | Option B: dedicated isolated runtime |
| --- | --- | --- |
| Shape | A separately provisioned environment on the existing workstation, sharing its kernel, with delegated cgroup v2, protected runtime identities, a trusted controller and an isolated Worker. | An operator-controlled VM (or dedicated physical host) with its own kernel, UIDs, filesystem, network and snapshot/rollback boundary. |
| Process containment | Possible with a delegated subtree and pre-exec membership; **unverified**; current WSL2 has no usable delegation. | VM boundary plus a guest cgroup subtree; easier to make exclusive and reproducible; still requires a guest probe. |
| Identity separation | Requires root-created users and careful socket/peer-credential design; same-UID agents remain a threat if misconfigured. | Separate guest UIDs are straightforward; the host and guest are distinct identities. |
| Filesystem boundary | Private mounts are possible, but WSL2 9p, `/mnt/*` and Windows interop create host paths and escape surfaces. | No host shares required; guest disk can be isolated and snapshotted; no Windows interop. |
| Network boundary | Namespaces and nftables are possible in principle; WSL2 networking and host forwarding complicate proof. | Host-only management network, no bridged/NAT egress, optional explicit proxy; easier to prove deny-by-default. |
| Trusted time / anchor | Same host; a host-side anchor is still a separate domain but the host is the same failure domain. | Guest time can be monitored; a host-side or external anchor is a clearer separate domain. |
| Operational complexity | High: root/systemd/cgroup/namespace setup, WSL2-specific exceptions, ongoing fragility across updates. | Moderate-high: VM image, updates, console/SSH, backups, snapshots; fewer per-run exceptions. |
| Cost | Near zero incremental on existing hardware. | No recurring cloud cost if local; disk/RAM on the existing workstation. A cloud VM would add cost and data exposure and is not approved. |
| Reproducibility / recovery | Host-specific; snapshotting the whole environment is awkward. | Snapshots and rollback are first-class; a disposable guest is easy to recreate. |
| Suitability for a personal project | Attractive on cost, but the current WSL2 host cannot meet the minimum boundary without root changes and does not isolate the Windows host. | Best practical balance: strong blast-radius reduction, reversible experiments, no recurring fee. |
| Main residual risk | Host kernel/WSL2/Windows integration; same-kernel escape; configuration drift. | Hypervisor/host compromise; image supply chain; guest patching. |

**Do not assume that a Docker CLI, a container image or rootless mode alone
establishes these guarantees.** A rootful Docker daemon is a host-root control
boundary. A rootless container shares the host kernel and is not a VM. An image
is a file, not proof of runtime mounts, network, identity or process ownership.

**Recommendation: Option B, a local operator-controlled VM.** The current
WSL2 host cannot provide a delegated cgroup, separate UIDs, a clean filesystem
boundary and a separate failure domain without root changes and ongoing
fragility. A local VM provides a separate kernel and identity space, a
host-only network, snapshot/rollback and a clean place to prove containment,
for no recurring cloud cost. A dedicated physical Linux host would be equally
acceptable and simpler than nested virtualization; a second WSL2 distribution
would not be, because it shares the kernel and host integration.

**One concrete next environment-validation step:** have the operator provide an
existing or disposable local Linux VM, then run a provider-free capability and
containment probe in it. Do not provision it from this task and do not install
OpenCode or credentials. See §11.

## 7. Recommended environment

Target environment, not yet provisioned:

- A local KVM/QEMU, Hyper-V or equivalent VM, or a dedicated physical Linux
  host. No cloud resource and no nested container as the primary boundary.
- A modern Linux kernel with a unified cgroup v2 hierarchy, systemd, user/mount/
  network/PID namespaces and a delegated subtree for the controller. Exact
  feature availability must be probed, not assumed.
- Separate non-root identities: a protected issuer/ledger identity, a
  controller/supervisor identity, and a Worker identity. The Reviewer may use a
  fourth identity or a separate guest. Agents must not share the controller or
  issuer UID.
- The controller owns the delegated cgroup and the launch handles. The Worker
  cannot write cgroup control files, read the issuer key, open the controller
  socket or join another container.
- A read-only base image and read-only executable/configuration/dependency
  mounts; a disposable HOME/XDG/TMP; one workspace mount or a verified
  base-plus-overlay. No shared folders, clipboard, 9p/virtiofs host shares or
  Windows interop.
- Host-only management networking, no bridged or NAT egress. Provider access,
  when eventually authorized, goes only through an allowlisted TLS proxy or
  transport adapter with its own identity.
- A trusted operator console or SSH session with hardware-backed
  authentication. The approval display is not an agent terminal and is not
  writable by the Worker.
- A monitored time source and an independent anti-rollback anchor outside the
  guest's rollback domain. The anchor may be a host-side protected file or
  separate media, accessed through a narrow issuer-only channel.
- Scoped provider credentials only after stages 1–7 pass; injected only at the
  transport, never in the agent environment or workspace. No fallback account
  or model.
- Snapshots before each authorized stage; evidence copied out and hashed;
  restore/rollback tested before the first live request.
- A documented trust statement: host, hypervisor, firmware, operator device and
  provider remain trusted or explicitly accepted residual risks.

## 8. Deployment prerequisite matrix

Severity: **Blocker** = no live inference or execution until it passes.
**Blocker (stage 9/10)** = required before the end-to-end review or Git
mutation, but not before the earlier provider-free stages. Every item below is
blocking for its stated stage; none is advisory.

| # | Area / item | Required evidence | Current state | Operator prerequisite | Acceptance test | Severity |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Process containment: owned container | Exclusive delegated cgroup v2 subtree, controller-held directory FDs, unique cgroup, no writable control files for the Worker, verified `cgroup.procs`/`cgroup.kill`. | **Blocked** — `NO_SAFE_RUNTIME_AVAILABLE`; no delegation established. | Provision the delegated subtree and a controller identity. | Synthetic child is in the owned cgroup before exec; migration is denied; population is empty after stop. | Blocker |
| 2 | Process containment: pre-exec membership and launcher ownership | Child enters the container before `exec`; the launcher cannot exist unreported; a blocked `Popen` cannot orphan a session; direct-child `pidfd` is held. | **Blocked** — separate-session launcher race reproduced; no fix. | A trusted helper/broker that enters the cgroup before exec and reports readiness, not a post-launch PID. | A blocked launch leaves no untracked launcher or descendant; every descendant is in the owned cgroup. | Blocker |
| 3 | Process containment: descendant termination | Fork, double-fork, `setsid`, daemonization and blocked children are contained; group-wide stop; no kill by recycled PID; unrelated processes survive. | **Blocked** — `setsid` escape demonstrated; group stop is not tree evidence. | A kernel/cgroup mechanism that actually supports group-wide termination. | All synthetic descendants are gone; the cgroup is empty; an unrelated process remains alive; evidence is retained. | Blocker |
| 4 | Process containment: cleanup and resource bounds | Owned directories, sockets, ports, descriptors and mounts removed; evidence written once; no unrelated CAO/tmux killed; pids/memory/CPU limits. | **Partial** — synthetic cleanup checks exist; synchronous operations are not hard-bounded. | Fresh VM avoids the active CAO/tmux host; resource limits configured. | Cleanup evidence is complete; a failed cleanup blocks success; the host remains intact. | Blocker |
| 5 | Trusted authorization: authenticated human | Trusted interface, hardware-backed operator authentication, exact canonical request display, affirmative action bound to the request digest. | **Synthetic only** — fixture HMAC, caller-supplied identity, key and time. | Operator console/SSH and a hardware key or equivalent. | Wrong operator, key, request or digest is rejected; the exact request is displayed before approval. | Blocker |
| 6 | Trusted authorization: protected issuer and trust policy | Separate issuer identity/service, protected private key, pinned public key and trust policy, key ID/algorithm, rotation and revocation. | **None** — no key, no envelope key ID/algorithm. | Create the issuer identity, key and out-of-band public-key pin. | Agents cannot read the key; unknown/revoked keys are rejected; rotation and revocation tests pass. | Blocker |
| 7 | Trusted authorization: durable anti-rollback | Monotonic high-water mark/checkpoint outside the ledger's rollback domain; stale database/snapshot detection; defined recovery. | **None** — SQLite fixture can be restored. | Host-side protected anchor or separate device. | Restoring an old database blocks admission; an ahead/behind anchor is reconciled or blocks; no counter reset. | Blocker |
| 8 | Trusted authorization: trusted time | Monitored clock, skew/backward-jump detection, trusted reference, persisted last accepted time; expiry and revocation use it. | **None** — `now` is a caller argument. | NTP/chrony and a host time reference. | Clock rollback fails closed; expired approval is rejected; audit ordering uses a durable sequence. | Blocker |
| 9 | Trusted authorization: one-time consumption | Serialized transition plus durable audit plus anchor advance; consumed/revoked/expired are terminal; IDs are never reissued. | **Synthetic only** — `BEGIN IMMEDIATE` fixture; no anchor or audit ordering. | Protected ledger and recovery protocol. | Two concurrent consumes produce exactly one success; revoke before/after admission is handled; crash points recover. | Blocker |
| 10 | Hermetic OpenCode: CLI version/schema | Pinned version, authoritative schema, exact accepted flags, `#max` semantics, `run`/`mini` choice, exit codes. | **Blocked** — historical help only; command builder is an unexecuted sketch. | Install the pinned CLI in the VM and capture version-matched schema/help under a hermetic boundary. | Exact argv is accepted; unknown flags are rejected; no network; version and schema match the pin. | Blocker |
| 11 | Hermetic OpenCode: executable provenance | Signed/attested artifact or independently verified hash, dependency closure (Node, native libraries), read-only install, FD-bound exec. | **Local static only** — path hash, no provenance or dependency closure. | Provide the artifact/provenance and a root-owned read-only install. | Substitution after measurement is blocked; `/proc/<pid>/exe` matches; dependency closure hash matches. | Blocker |
| 12 | Hermetic OpenCode: effective configuration | Exact config layers, no inherited global/project config, raw-byte digest, read-only mount, resolved effective config, empty MCP/plugin inventory. | **Unverified** — static project policy only. | Dedicated HOME/XDG, no personal config, pinned project config. | Effective config matches the approved bytes; adding a global config has no effect; config swap is blocked. | Blocker |
| 13 | Hermetic OpenCode: filesystem isolation | Private mount namespace, read-only root/exe/config, one workspace mount, disposable HOME/XDG/TMP, no credentials/SSH/GPG/CAO sockets, no shared folders. | **Synthetic only** — fixed namespace fixtures; hermetic contract is static. | VM with no host shares; reviewed mount plan. | Writes/reads outside the approved paths are denied; only the overlay is writable; no host path is visible. | Blocker |
| 14 | Hermetic OpenCode: network and plugin isolation | Private network namespace, no direct egress, only approved proxy/IPC, no DNS/IPv6 bypass, no host loopback, no MCP/plugins/hooks, reviewed instructions. | **Synthetic only** — namespace/IPC test; no real transport; plugin isolation unverified. | Host-only management network and an allowlisted transport. | All unapproved destinations fail; no MCP/plugin is loaded; no inherited configuration supplies one. | Blocker |
| 15 | Provider controls: scoped credential | One provider/account, minimal scope, non-secret fingerprint, transport-only injection, revocation. | **None** — no credential is read or stored. | Operator creates a scoped credential outside the repository. | The agent cannot read the credential; a different fingerprint/account is rejected; revocation stops future use. | Blocker |
| 16 | Provider controls: restricted transport | TLS-verified allowlisted endpoint, pinned DNS/IP, no redirects or proxy bypass, size limits, no CAO API, no fallback. | **None** — synthetic IPC is not HTTPS provider transport. | Provide the transport/proxy and test endpoint. | Only the allowlisted endpoint is reachable; TLS failure and all other destinations fail closed. | Blocker |
| 17 | Provider controls: real request accounting | Count actual HTTP requests per admission, not CLI invocations; durable counter; deny or kill at budget + 1; audit. | **None** — no counter. | Proxy/transport with independent counting. | One CLI invocation that internally retries is counted as two requests and stopped; the ledger records one. | Blocker |
| 18 | Provider controls: no fallback and enforced cost | One model/account, no fallback, hard stop, provider cost metadata, free-tier confirmation, no paid alternate. | **Declarative** — constants and `"none"` fields only. | Policy and credential set with no alternate. | A rate limit or provider error stops the run; no retry, fallback or second account; the actual count is one. | Blocker |
| 19 | Reviewer: independent review | Separate Reviewer identity/home/session, read-only snapshot, no Worker/controller influence, no inherited MCP, independent verdict. | **Partial** — installed and sandbox-tested; runtime independence and MCP inheritance unverified. | Separate UID/`CODEX_HOME`, review bundle and model authorization. | Reviewer cannot write or reach the network; a seeded defect is found; no inherited MCP is present. | Blocker (stage 9) |
| 20 | Reviewer: exact artifact binding | Verdict binds task, manifest digest, base revision, diff SHA-256, output SHA-256 and policy version to an immutable snapshot; agent text is untrusted. | **Fixed synthetic fixture only** — `validate_verdict` is pinned to the pilot fixture. | Generate the review bundle from the exact run. | Mutated task, manifest, revision, diff, output or verdict is rejected; the exact artifact is accepted. | Blocker (stage 9) |
| 21 | Reviewer: no automatic merge | Human approval of the exact commit/diff; protected branch; no automatic PR or merge; approval is separate from review. | **Policy only** — repository rules; no automation exists. | Branch protection and a manual merge procedure. | The agent cannot push or merge; the approval binds one commit; the merge is a human action. | Blocker (stage 10) |

## 9. Ordered acceptance sequence

Stages are cumulative but do not auto-enable one another. Each stage needs its
own task and explicit operator authorization, and every stage fails closed on
missing evidence, an unknown outcome, a timeout, a mismatch or an unverified
cleanup. A pass at stage N is not authorization for stage N+1.

| # | Stage | Concrete test | Pass criteria | Fail-closed condition |
| --- | --- | --- | --- | --- |
| 1 | Process containment with synthetic descendants | In the candidate VM, place a synthetic child in an owned cgroup; fork, `setsid`, open files/sockets and block. Stop the owned tree; verify an unrelated process survives. | Pre-exec membership; all descendants contained; group stop; cgroup empty; unrelated process alive; bounded evidence. | Any survivor, unknown PID, non-empty cgroup, unsafe cleanup or failed evidence blocks. |
| 2 | Trusted admission measurements | Mutation matrix: after approval, substitute or mutate each of the 15 measured fields, plus symlink swap, environment injection, descriptor inheritance and permission override. | Every mutation is detected; admission is refused; no process is launched. | Any undetected mutation, missing field or launch attempt blocks. |
| 3 | Protected approval issuance and consumption | Real issuer key under a protected UID; trusted clock; anchor; operator authenticates; issue one approval; attempt concurrent consumption, expiry, revocation and stale-state restore. | Exactly one consumption; revocation/expiry/stale state rejected; audit and anchor advance. | Any second success, rollback acceptance, clock ambiguity or missing anchor blocks. |
| 4 | Provider-free hermetic OpenCode startup | Start the pinned CLI in the private mount/network/UID boundary with no credentials and no prompt, under a mode that makes no request. | Exact executable and argv; exact environment and descriptors; no egress; effective config observed; clean exit. | Any network attempt, unexpected file, credential access, config mismatch or non-zero unexplained exit blocks. |
| 5 | Effective permissions and plugin isolation | In the hermetic boundary, attempt writes outside the workspace, reads of protected paths, network connects, shell/subagent creation, and plugin/MCP loading. | Every denied operation fails at the OS level; the observed permission set equals the approved set; no plugin/MCP. | Any extra capability, inherited MCP or model-only denial blocks. |
| 6 | Isolated provider transport without credentials | Start a local TLS test endpoint with a test certificate; allow only that endpoint; attempt other IPs, DNS names, redirects, IPv6 and host loopback. | Only the test endpoint is reachable; TLS verification and deny-by-default hold; no credential is present. | Any bypass, redirect, DNS/IPv6 path or credential exposure blocks. |
| 7 | Independently enforced request accounting | Use a synthetic runtime that makes one logical call but retries internally; the transport must count two HTTP requests and stop. | Counter increments per actual request; the second request is denied; ledger records the admission; no fallback. | Counting CLI invocations, missing ledger, second request allowed or retry after stop blocks. |
| 8 | Separate authorization for the first real inference | Operator reviews the exact canonical request, model, variant, free tier, scope, expiry and budget `1`; issuer signs; controller verifies all measurements. | One explicit approval; one provider request; actual count `1`; no retry, fallback or alternate account. | Missing approval, count `2`, paid/alternate model, expired approval or any unverified control stops. |
| 9 | One bounded end-to-end task with independent review | One scoped task, one Worker request, a disposable workspace, an exact diff and an independent read-only Reviewer. | Task, manifest, revision, diff, output and verdict are bound; review is independent; no merge. | Any binding mismatch, review contamination, retry or automatic mutation blocks. |
| 10 | Human approval for any Git mutation | Operator reviews the exact commit/diff and approves the mutation separately from the review. | Approval binds the exact commit/diff; branch protection holds; merge is manual. | Any automatic commit, push, PR or merge blocks. |

### The one-request budget

`1` means one **actual provider request**, not one CLI invocation and not one
logical task step. Stage 7 must prove that a runtime which internally retries
produces a count of `2` and is stopped. Stage 8 may make exactly one real
provider request. If the free model is unavailable, rate-limited or returns an
error, the run stops; there is no retry, no fallback and no paid alternate.
`actual_model_calls` becomes `1` only after that request is observed by the
transport, and it is recorded with the provider response metadata.

## 10. Minimal operator setup requirements

All items are future requirements; none is provided by this repository.

| Area | Minimum setup | Evidence to retain |
| --- | --- | --- |
| Environment | A local Linux VM or dedicated host, separate from the active CAO/WSL2 host; no cloud provisioning. | Hypervisor/image version, kernel version, VM configuration. |
| Kernel and cgroup | Unified cgroup v2, a delegated subtree for the controller, namespace support, `pidfd`, `close_range`, `openat2` and mount features actually probed. | Capability probe output and exact kernel/config values. |
| Identities | Separate issuer, controller and Worker UIDs; no shared login or socket; least privilege. | UID/GID map, file ownership, socket modes and peer-credential test. |
| Controller | Pinned reviewed code, read-only install, measured startup, protected policy and trust store. | Code digest, startup measurement, policy digest. |
| Issuer and ledger | Protected service, reviewable signing envelope, key lifecycle, durable state. | Key ID/algorithm, public-key pin, issuance/consumption audit. |
| Time and anchor | Monitored time source; independent high-water mark or external ledger. | Skew report, anchor version/digest, recovery test. |
| Operator interface | Console or host-only SSH with hardware-backed authentication; exact request display. | Authentication method, display transcript without secrets. |
| Filesystem | Read-only base, executable, config and dependency mounts; one workspace mount or verified overlay; disposable HOME/XDG/TMP. | Mount table, inode/device map, denial probes. |
| Network | Host-only management; no bridged/NAT egress; allowlisted TLS proxy only when authorized. | Namespace/interface/ruleset evidence, egress denial probes. |
| Credentials | One provider/account with minimal scope, transport-only injection, revocation path. | Non-secret fingerprint, scope, injection test, revocation test. |
| Reviewer | Separate identity/home and read-only artifact bundle; no inherited MCP. | Layer/config digest, sandbox probe, review binding. |
| Recovery | Snapshots before each stage; verified restore; evidence copied out and hashed. | Snapshot IDs, restore test, evidence manifest. |

## 11. Stop/go criteria and next task

### Go for stage 8 only if

- stages 1–7 pass with retained evidence;
- every **Blocker** row in §8 passes, including process containment, issuer,
  trusted time, anchor, hermetic startup, effective permissions, transport and
  request accounting;
- the permission contradiction and the Git read/write policy are resolved in a
  versioned contract;
- the operator approves the exact canonical request, model, variant, free tier,
  scope, expiry and budget `1`;
- the transport is configured for one model, one account, no retry and no
  fallback;
- the kill/stop path and evidence path are tested, and the operator is present.

### No-go or immediate stop if

- any measurement is missing, stale, unreadable or mismatched;
- a second provider request is attempted or counted;
- an unapproved network destination, DNS name, redirect or credential is used;
- the effective model, variant, permissions, MCP, plugin or configuration
  differs from the approved intent;
- a descendant survives, the owned cgroup is non-empty or cleanup is unverified;
- the approval expires, is revoked, the clock jumps, the anchor mismatches or
  the ledger outcome is unknown;
- the Reviewer cannot bind the exact artifact or independence is not proven;
- the operator is unavailable or the trust statement changes.

On stop: terminate only the owned container, preserve bounded evidence, revoke
the approval, do not retry, do not fall back, do not reset counters, and report
the exact failed stage.

**Current verdict: NO-GO for every live stage.** The repository has consistent
offline contracts and synthetic fixtures, not a trusted runtime. Operator-
controlled, separately isolated infrastructure is required before any real
Worker can be admitted. `runtime_allowed` remains `false` and
`actual_model_calls` remains `0`.

**Sequencing note:** this plan supersedes earlier "next task" suggestions for
the environment path, including the ledger crash-protocol suggestion at the end
of [ADR 07B.11](adr-07b11-trusted-issuer.md). The ledger crash protocol remains
required before stage 3; it is not cancelled or weakened.

### One next task

**TASK 07B.14 — Provider-free capability verification on an operator-provided
isolated VM.**

The operator supplies an existing or disposable local VM; this task does not
provision it. The task performs a read-only inventory plus one synthetic,
provider-free containment probe: kernel and cgroup v2 state, delegated subtree,
UID separation, user/mount/network/PID namespaces, `unshare`, `close_range`,
`openat2`, `pidfd`, Landlock availability, nftables, read-only bind mounts,
trusted time, snapshot/restore, and absence of host shares or Windows interop.
It places a synthetic descendant in an owned cgroup, forks, calls `setsid`,
stops the owned tree, verifies an empty container and an unrelated process
survives, and writes `docs/07b14-vm-capability-report.md`. It must not install
OpenCode, create credentials, contact a provider or start an agent session.
Its output is one go/no-go recommendation for stage 1 only.

## Verification of this task

- Reviewed `AGENTS.md`, the approval and Worker contracts, the offline workflow,
  the synthetic launchers, and the existing runtime, issuer, network, Reviewer
  and compatibility documents.
- No code or contract changed, so no test was added or run. Existing tests were
  read to confirm what the fixtures actually prove.
- No workflow engine, approval service, process supervisor, container wrapper
  or fixture framework was added.
- `git diff --check` and Markdown local-link validation were run; results are in
  the task report.
- No credential, provider, agent session, CAO process or real model request was
  used. `runtime_allowed` is `false`; `actual_model_calls` is `0`.
