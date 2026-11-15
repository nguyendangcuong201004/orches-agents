# Offline authorization and trust boundary

**Scope: synthetic offline fixtures only.** No component here authenticates a
real operator, creates a live approval, or enables execution. The runtime
decision remains [NO_SAFE_RUNTIME_AVAILABLE](adr-07b9-process-containment.md).
The [trusted issuer ADR](adr-07b11-trusted-issuer.md) records the current
`NO_TRUSTED_ISSUER_AVAILABLE` decision and the proposed anti-rollback boundary.

## Actors and threat model

The human operator is the intended approver; the controller, future issuer,
consumer, and process supervisor must be independently trusted for their
respective functions. Their current same-UID implementation does **not**
establish that separation. The Planner, Worker and Reviewer are untrusted:
none may authorize its own execution, select the trusted issuer or time, or
alter approval state. A generated manifest, an agent-written approval file, or
a JSON identity string is not proof of human consent.

Threats include forged approvals; modified manifests, workspace paths or
revisions, policies, contracts, executables and configuration; model or paid
fallback substitution; inflated timeout or request budgets; retries; replay,
concurrent consumption, expiration and cancellation; database replacement,
symlinks, partial writes and interrupted transactions; access to files by
untrusted processes; caller-controlled time; and confusion between processes
sharing a Unix UID. Transactional consistency does not protect an attacker-
controlled database or authenticate the issuer.

## Offline contract and ledger

`ApprovalRequest` is an immutable, closed-field proposal for one execution:
request and task IDs; manifest, policy, contract, executable and managed-config
digests; workspace identity and revision; executable identity; provider,
model, variant and requested tools; duration, provider request budget, retry
and fallback policies; and expiration. JSON duplicate, unknown and missing
fields and malformed types are rejected. Canonical JSON uses sorted keys and
fixed separators. The exact request digest binds every dimension; mutations
need a new authorization. The project model and variant remain pinned, retries
and fallback are `none`, and the fixture budget is one request. No credentials
belong in the request.

TASK 07B.12 adds version 2 of this same request as the canonical offline
execution intent: it explicitly includes `network_policy_digest`,
`authentication_scope` and `git_operations`, in addition to the fields
above. Version 1 retains its original canonical encoding for historical
fixture compatibility, but cannot pass version 2 reconciliation; omitted
security fields are never inferred. The request digest covers the version.
Default Git operations are now exactly `("read",)`: commit, push and merge
are not granted. This is declarative policy, not a sandbox for a shell.

`runtime/offline_workflow.py` validates a synthetic Planner's manifest with
the existing controller, compares its digest, workspace, policy, runtime
contract and tool grants to the v2 intent, and reconciles the intent with
`WorkerRuntimeSpec` including executable/configuration, network, authentication,
Git and budget bindings. It evaluates a synthetic HMAC authorization and
fixed Worker output, then uses the existing fixed synthetic Reviewer verdict
validator together with task, manifest, revision, output and version bindings.
The existing Reviewer validates only its pinned pilot fixture, not arbitrary
reviews. The result distinguishes fixture failures and blocked runtime
prerequisites. It performs no agent work and its `passed` status proves
contract consistency for fixture data only; it is not an independent review,
operator approval, provider accounting, or a security boundary.

`OperatorAuthorization` separately contains an authorization ID, claimed
operator identity, request digest and signature. `ConsumptionRecord` records
an authorization ID and state. The fixture verifier accepts a caller-supplied
test-only HMAC key and evaluation time: a successful check means **only**
that the supplied fixture matches, not that a human was authenticated. The
read-only `dry_run` reports structure, binding and fixture status and whether
the supplied state would reject replay. Its state and time are not trusted
sources and it never launches a process.

The older `Approval`/`OfflineConsumer.consume` and `AuthorizationRecord`
examples remain for compatibility. They do not implement this complete request
schema and must not be used as live authorization. The newer fixture path is
also not a live launch gate.

The existing offline SQLite ledger stores fixture records in its existing
table. It creates new databases exclusively with private file permissions,
checks the exact schema and observed file identity, rejects final-component
symlinks, and uses `BEGIN IMMEDIATE` for consumption. Issued records transition
once to consumed or revoked; revoked and consumed records cannot be consumed.
Expiry is checked at consumption. Concurrent tests use independent SQLite
connections; an unsuccessful or interrupted transaction must not report
success. Database errors reject the operation.

The file checks are defense in depth, not a protected database: a same-UID
attacker can modify contents, parent paths, sidecars or replace a file between
checks and SQLite's open. Reopening a replaced database in a new object is not
an independently trusted identity. The ledger has no authenticated clock, no
trusted recovery/rollback anchor and no protection from restoring an old copy.
Database permissions do not authenticate the operator. Offline replay tests do
not resolve these live trust and rollback threats.

## Future issuer boundary

Use a separately protected approval service with authenticated human
interaction and a distinct OS/service identity inaccessible to agents. The
service displays a canonical request and signs its digest and unique
authorization ID with an independently provisioned asymmetric key. The
trusted controller has pinned public verification keys, checks authorization
and request bindings against independently measured execution state, and
atomically consumes through an independently protected durable store before a
supervisor may launch. Real issuance, endpoint design, protected keys, signing
algorithm and deployment are not implemented here.

An operator-controlled provisioning procedure must establish the initial
public-key trust root outside agent control; key rotation requires an
authenticated update of the controller's trust policy, and revocation must
disable compromised keys and outstanding approvals. Protect key material in
the issuer's separate boundary, record audited key identifiers and avoid
personal SSH/GnuPG keys. A trusted time source, durable anti-rollback state,
separation from same-UID agents and a documented crash/cancellation policy
are prerequisites. A caller-generated HMAC or an agent-writable file is not
that boundary.

## Request and cost enforcement

One OpenCode CLI invocation may make **multiple provider requests**. A declared
budget is not an enforced budget; independently trusted request accounting and
enforcement must control retries and fallback at the actual provider transport.
A free-looking model name does not prove zero cost. No provider transport,
request counter or hard cost control exists here.

Live execution remains blocked by process containment and launcher ownership,
unverified CLI schema and effective tool permissions, MCP/plugin/hook
isolation, absent real transport and scoped authentication, absent trusted
operator identity, and absent request and cost enforcement.
`runtime_allowed` stays false and `actual_model_calls` stays zero.
