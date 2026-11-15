# ADR 07B.11: Trusted issuer and anti-rollback authority

**Decision: `NO_TRUSTED_ISSUER_AVAILABLE`.** This is an architecture decision,
not evidence that any issuer, protected state, trusted clock or Worker runtime
has been deployed. The preferred future candidate is a separately protected
local service, conditional on the independent protections below. The separate
process-containment decision remains
[`NO_SAFE_RUNTIME_AVAILABLE`](adr-07b9-process-containment.md).

## Threat model and options

The human operator and separately protected issuer, controller, ledger authority
and supervisor are trusted only after their isolation and integrity are
independently established. Planner, Worker and Reviewer are untrusted: none may
authenticate itself, create authoritative approval, choose trust roots or
verify its own admission. Agent-created files and claimed JSON identities are
untrusted proposals. Threats include request/policy substitution, forged
approval, an impersonated operator interface, stolen keys, stale revocation,
concurrent or restored-state replay, misleading clocks, crashes and same-UID
filesystem, process and socket access. Host root or a compromised operator
device is outside the proposed local UID boundary; an independently protected
anchor is needed to detect rollback of that host's state.

| Option | Separation and feasibility | Decision |
| --- | --- | --- |
| Same-UID local service | Same-UID processes can potentially read or replace files, signal/trace processes or impersonate peers; filesystem modes and an inode check do not create a boundary. | Reject as independently secure. |
| Separate OS identity and protected local service | Least-privilege service, protected key and ledger files, authenticated IPC and protected operator interface could be practical and low-cost on WSL2. Requires operator-controlled identity, access controls, trusted controller and an independent rollback anchor; none is demonstrated. | Preferred future candidate, **not available** now. |
| External issuer and ledger | A separately administered device or service can isolate identity and durable state from the Worker host, using authenticated transport and pinned trust roots. It introduces availability, administration, recovery, network dependencies and possibly cost; remote hosting alone does not prove anti-rollback. | Viable alternative, **not assessed or deployed**. |

No user, group, service, key, socket or remote infrastructure was created in
this task. Selection of a future candidate is not authorization to deploy it.

## Trust boundaries and responsibilities

```text
 Human -- authenticated, trusted display/affirmation --> [issuer: separate identity]
                                                             |
 proposal <-- Planner / Worker / Reviewer (untrusted)        | signed request digest
     |                                                       v
     +--> [trusted controller: independently measure] --> [ledger authority]
                  |                                     atomic admission + audit
                  |                                          |
                  |                              [independent rollback anchor]
                  v
          [trusted supervisor: future owned process boundary] --> Worker
```

The issuer authenticates the human, displays the exact canonical execution
request, records an affirmative action tied to its digest, and signs an
authorization. The ledger authority owns issuance, revocation and durable
one-time consumption, independently of the agents; it must obtain trusted
time and order audit events. It can be co-located with the issuer only if both
are protected from the controller and agents and state rollback is independently
detectable. The controller independently measures and checks the actual inputs
against the authorized request and obtains a one-time admission decision.
The supervisor enforces the independently authorized execution and cleanup.
All components fail closed on missing identity, state, time, connectivity or
evidence. Current project code does none of this live.

For the local candidate, authenticate IPC in both directions using protected
Unix socket ownership/mode and peer credentials, with distinct service and
controller identities; do not grant agents access to the socket, controller
identity, service executable, policy or key. Peer credentials alone do not
distinguish an untrusted process sharing the controller UID. Independently
verify Worker confinement and prevent process tracing, credential theft and
socket inheritance. The human interaction must use an independently trusted
interface and authenticated operator session, not an agent-controlled terminal
or file. It displays all execution-sensitive fields and the request digest,
then requires a deliberate approval bound to that exact request; an untrusted
proposal cannot stand in for that action. The exact operator authentication
mechanism and secure WSL2 deployment remain to be selected and tested.

## Key lifecycle

Propose a reviewed standard **Ed25519** signature implementation conforming
to RFC 8032, not a new signature algorithm or the fixture HMAC. A versioned,
domain-separated signed authorization envelope must bind the canonical request
digest, globally unique authorization ID, issuer, key ID, algorithm, issuance
and expiry metadata, and policy/version context. The verifier must select keys
from a separately protected trust policy: reject unknown, revoked or inactive
key IDs, algorithm substitution, ambiguous encodings, untrusted issuer and
invalid signatures. This envelope is a future specification; the present
`OperatorAuthorization` has neither key ID nor algorithm and is fixture-only.

Establish the initial public-key pin by an operator-verified out-of-band
procedure into a controller-owned trust store inaccessible to agents. The
issuer protects its private key under the separate service identity or a
reviewed hardware-backed signer; no key material is stored in this repository.
Provisioning and recovery require authenticated operator action. Rotate by
publishing a separately authenticated trust-policy update, allowing a
controlled overlap, then retiring the old key. Revocation immediately disables
future admissions signed by that key, including outstanding approvals, unless
a separately reviewed policy is stricter. On compromise, stop admissions,
revoke the key and affected outstanding approvals in the authority, independently
re-establish the trust root, audit/reconcile state, and issue new approvals.
Protect trust-policy and key-status versions against rollback as well.

## Approval state machine and one-time admission

The authoritative ledger, not an agent's files or local fixture DB, enforces:

| From | Transition | Condition |
| --- | --- | --- |
| absent | `proposed` | Untrusted request submitted; grants nothing. |
| `proposed` | `issued` | Authenticated human affirmation, unique permanent authorization ID, signed binding, trusted time, and durable issuance commit. |
| `issued` | `consumed` | Atomic admission checks signature, current key and policy status, measured bindings, non-expiry and unconsumed state. |
| `issued` | `revoked` | Authenticated operator cancellation or issuer/key revocation. |
| `issued` | `expired` | Trusted time reaches expiry; expiry can be computed on admission and materialized for audit. |

`consumed`, `revoked` and `expired` are terminal for admission. No unissued,
consumed, revoked or expired authorization is consumable; IDs, including
consumed IDs, are never reissued. Concurrent admission, cancellation and
revocation must serialize at the authority, with the state transition and its
durable ordered audit record in the same transaction. Revocation before that
transaction wins and blocks admission; revocation after admission is not a
retroactive un-consume and needs a separate stop policy.

Admission is distinct from execution: after committed consumption, a failed
launch, timeout, lost response or crash does **not** restore the authorization.
The controller queries the authoritative decision by ID, records an unknown or
failed launch as appropriate, and requires a new human approval for another
attempt. Never blindly retry a launch after an ambiguous crash. SQLite
one-use consumption alone cannot deliver exactly-once Worker execution.

## Durable anti-rollback and recovery

The future authoritative ledger must maintain durable monotonic event versions,
unique IDs and authenticated ordered audit records for issuance, consumption,
revocation and key/policy changes. A hash chain or sequence stored only in the
same rollbackable SQLite database does **not** prevent restoration of a stale
copy. The existing fixture permits exactly that; its regression test demonstrates
the limitation rather than protection.

Require an independently protected, non-rollbackable high-water mark and
checkpoint digest outside the ledger's rollback domain, or an independently
protected external ledger with equivalent verified monotonic guarantees.
Admission must not succeed while the authority cannot verify current anchor
state. Version conflicts, missing checkpoints or stale snapshots fail closed.
An authenticated append-only audit trail assists investigation but is not an
anchor if it can be rolled back together with the ledger.

The authority must specify and test an ordered crash protocol before deployment:
durably commit a pending transition and audit entry, advance the independent
anchor with its version and digest, then publish an admission decision only
after both are durable. Recovery reconciles pending entries and the anchor
without issuing a second decision; an anchor ahead of recoverable state, a
conflicting digest, missing entries or an unknown outcome blocks admissions
and requires authenticated operator intervention. The protocol must serialize
concurrent writers and be independently reviewed for all crash points; this
ADR is not proof it has been implemented. Backups and snapshots must include
state, key/policy history and audit, be verified against the independent anchor,
and never restore an earlier admission state as current. Lost authoritative
state or an unavailable anchor blocks admissions; do not reset counters to
resume. The anchor's own compromise, rollback and availability are separate
threats and must be assessed, not assumed away.

## Trusted time

The issuer and ledger authority—not a Worker, request or caller—must use a
trusted, monitored wall clock for expiry, key validity, revocation effective
time and audit timestamps. Detect backward jumps or excessive skew against a
separately trusted reference and fail closed until reconciled. A monotonic
clock bounds elapsed time within a boot but does not establish UTC and cannot
alone survive reboot. Persist and protect last accepted time and sequence
against the same rollback threats; after restart obtain a trustworthy time
before issuing or consuming. Use the durable sequence, not wall-clock
timestamps, for audit ordering. No trusted time source has been established.

## Binding review and prerequisites

Version 1 of `ApprovalRequest` binds the manifest, workspace path/revision,
runtime policy and contract digests, executable path/digest, managed config
digest, provider, model, variant, requested tools, duration, request count,
retry/fallback and expiry. It does **not** explicitly bind the
`WorkerRuntimeSpec.network_policy_digest`, `authentication_scope` or Git
operations. A general runtime-policy digest is not proof it includes those
values: a future versioned contract must bind and independently verify them,
or bind a canonical execution-spec digest containing them. No automatic
mapping between the two existing types or independent measurement is
implemented at the time of this ADR. TASK 07B.12 adds explicit fields in version
2 and fixture reconciliation; version 1 is not accepted by that workflow.
Paths and Git revision strings alone also do not prove filesystem
identity, clean workspace content or executable identity at launch; protect
measurement-to-use against substitution. Current authorization envelope lacks
key ID, algorithm and protected policy version.

At the time of this ADR, `worker_runtime.GIT_OPERATIONS` included `commit`; repository
instructions prohibit agent commits unless specifically requested by the
operator. Do not treat that tuple as permission to commit. Resolve and
explicitly bind the effective per-task Git policy before any live execution;
this ADR changed no Git permission. TASK 07B.12 subsequently made the default
Worker specification read-only.

Deployment additionally requires demonstrated operator authentication, UID
and IPC isolation, protected keys and trust policy, anchor and trusted clock,
durable recovery, safe process containment and launcher ownership, hermetic
OpenCode execution and verified CLI schema, effective MCP/plugin/tool
permissions, restricted provider transport and scoped authentication,
independent request accounting and cost enforcement. One CLI invocation may
make multiple provider requests. `runtime_allowed` remains false and
`actual_model_calls` remains zero.

## One bounded next task

Independently review and model the proposed ledger/anchor crash protocol with
synthetic state-machine fixtures, including every commit/anchor/publish crash
point and stale-state recovery. Do not deploy an issuer, create real keys, or
connect it to a Worker as part of that task.
