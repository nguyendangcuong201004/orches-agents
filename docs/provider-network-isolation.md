# Provider Network Isolation

**Status: real process-enforced synthetic network boundary and controlled IPC implemented; real provider egress blocked.**
TASK 07B.5R2 implemented a real, unprivileged Linux network namespace for a
synthetic Worker, direct host-connect denial, and a controlled Unix socketpair
IPC channel to a trusted parent. No real provider was contacted.
`runtime_allowed` remains `false`.

## Advisory vs enforced networking

**Advisory connection policy** (`AdvisoryNetworkPolicy`): Determines whether a
requested destination is approved. This is a Python-level check that only
constrains cooperative callers. It is NOT OS enforcement.

**Process network boundary**: A real Linux network namespace created with
`unshare --net` (unprivileged user namespace). The restricted process has only
`lo` and cannot reach host listeners. There is no `ProcessNetworkBoundary`
placeholder class; advisory policy and launcher-backed isolation are separate.

A process that does not call the advisory policy is NOT constrained by it.
Only the process network boundary provides actual isolation.

## Selected network architecture

The synthetic Worker runs in a separate Linux network namespace. Its only
approved forwarding path is a fixed parent-owned IPC operation targeting a
synthetic listener. The separate advisory policy is not enforcement for
arbitrary processes. Real Worker and Reviewer provider networking is not
implemented or authorized.

## Trust boundaries

| Component | Network access | CAO API access |
| --- | --- | --- |
| CAO server | Loopback only (protected) | N/A (it IS the API) |
| Synthetic Worker | Direct host connections denied; fixed synthetic IPC | Direct host connection denied |
| Real Worker / Reviewer | Not established | Not established |
| Controller | Host networking for fixed synthetic listeners | No CAO access needed for this test |

## Synthetic endpoint verification

Tests verify:
1. Approved synthetic endpoint access succeeds.
2. Unapproved endpoints are denied.
3. Synthetic CAO-like management endpoints are denied.
4. Host loopback is not unintentionally exposed.
5. Unauthorized destination IPs are denied.
6. IPv6 cannot bypass the policy.
7. Unapproved redirects are rejected (no redirect following).
8. DNS/address mismatches cannot widen access (literal hostname matching).
9. Inherited sockets cannot bypass restrictions (each connection is evaluated).
10. Failed connections never fall back to host networking.
11. Timeout and interrupted execution clean up owned resources.

## CAO API denial

The synthetic namespace test checks direct denial of a host-side CAO-like
listener. It does not establish a real Worker's complete CAO authority boundary.

## DNS, IPv6 and redirect behavior

- **DNS**: No DNS resolution is performed. Hostnames are matched literally
  against the allowlist. This prevents DNS rebinding attacks.
- **IPv6**: All IPv6 destinations are denied by default. Only IPv4
  (127.0.0.1) endpoints can be allowlisted.
- **Redirects**: Each connection is evaluated independently. No redirect
  following is implemented. An unapproved redirect target is denied.
- **Connection reuse**: Each connection is a new socket. No connection
  pooling or reuse across different destinations.

## Provider networking limitations

- No real provider endpoint has been tested.
- No TLS interception or credential-bearing proxy is implemented.
- No DNS resolution or hostname verification.
- No connection pooling or keep-alive.
- The synthetic network namespace is kernel enforced; the separate Python
  advisory policy is not. No production firewall or provider proxy is provided.
- A real provider integration would need a proper egress proxy (e.g., Squid,
  Envoy) with TLS termination and credential injection.

## Authentication boundary

- Credentials are scoped to one approved provider.
- No credentials in task manifests, AI-generated commands, or logs.
- No inherited controller authentication.
- No access to personal Codex/OpenCode credential stores.
- No shared Worker/Reviewer credential directory.
- Credential lifetime and revocation are documented but not implemented.
- A future credential adapter would connect at the network boundary's
  `connect()` method, after policy evaluation.

## Residual risks

- The Python-level advisory policy can be bypassed by a process that doesn't
  use it; the synthetic namespace boundary does not rely on that policy.
- No kernel-level firewall (iptables/nftables) is configured.
- No seccomp or cgroup restrictions on socket creation.
- The namespace test does not establish production provider isolation.

## Exact missing prerequisites for real inference

1. Kernel-level egress filtering (iptables/nftables) or a proper proxy.
2. Real provider endpoint testing (OpenRouter, NVIDIA).
3. TLS certificate verification for provider endpoints.
4. Credential adapter implementation (operator-approved, scoped).
5. Provider egress policy enforcement at the namespace level.
6. DNS resolution policy (allow only approved provider hostnames).
7. Connection monitoring and audit logging.
8. Rate limiting and cost enforcement at the network level.

## Controlled synthetic IPC (TASK 07B.5R2)

A parent process (outside the restricted namespace) and the synthetic Worker
(inside the namespace) share seven fixed Unix socketpair descriptors. The Worker sends
JSON requests; the parent validates them strictly and, only for the fixed
approved operation/target, contacts the approved synthetic listener and relays
the fixed response.

- Allowed operation: `synthetic_probe`
- Allowed target: `approved_fixture` -> maps to `127.0.0.1:18999`
- Strict exact schema: `request_id`, `operation`, `target`
- Extra fields, unknown operations/targets, oversized messages, invalid
  encoding are rejected.
- The Worker cannot supply URLs, IPs, ports, paths, commands or executables.
- No arbitrary relay: the channel is not a general-purpose proxy.
- Descriptor isolation: only stdin/stdout/stderr plus the seven fixed IPC
  descriptors are inherited; any other inherited descriptor is rejected.

## Direct connection denial

From inside the Worker namespace, direct connections to the approved host-side
listener, an unapproved host-side listener, a synthetic CAO-management listener,
and IPv6 endpoints all fail. This does not rely on the Worker calling the
advisory policy.

## What remains unverified

- Real provider egress and authentication.
- Real OpenCode process containment.
- Kernel-level firewall/egress filtering for real providers.

## TASK 07B.6 OpenCode transport gap

TASK 07B.6R2 adds a bounded connection-scoped newline frame buffer to the
synthetic parent and child. Frames arriving together are retained in order;
oversized or incomplete frames poison the reader. The namespace smoke sends
its oversized probe last. Parent and child use monotonic deadlines, but they
start them independently, not as a single end-to-end transaction deadline.
Malformed JSON handling, complete child-side error classification, and
cleanup ownership were not yet proven fail-closed. The older one-shot handler
remained at that stage. Do not treat this as a hardened production IPC
boundary or a real provider transport.

TASK 07B.6R3 keeps a child transaction deadline unchanged across sends and
response receipt. Bound child responses use the shared schema validator and
classify explicit rejection reasons; malformed and mismatched replies poison
the child reader. Parent and child still establish independent deadlines: the
parent does not receive a trusted transaction start from the controller, and
the outer 120-second controller watchdog remains the overall bound.

Cleanup evidence now separately records process-group absence, socketpair
closure, listener and IPC-thread termination, closed ports and root removal.
The smoke cannot pass before those checks succeed, but setup-failure ownership
and fatal malformed-request handling still require further work.

TASK 07B.6R4 is **partial**: malformed request schemas, extra fields and
encoding errors poison a shared parent reader, and only valid unknown
operations and targets are policy rejections. Unknown response reason codes
are invalid. The listener's thread stop event no longer shadows Thread's
internal stop method. At that stage the fixture still needed separate
connections, early setup ownership and an absolute evaluation deadline;
the legacy one-shot reader and its tests remained. Those changes did not
constitute final IPC acceptance evidence.

TASK 07B.6R5 uses one connection for approved and recoverable requests and a
separate connection for each fatal encoding, JSON, schema, extra-field,
oversized and incomplete-frame scenario. Each fatal probe attempts a later
request on that same connection; the parent closes the poisoned endpoint. The
approved synthetic listener must observe exactly two requests. The legacy
one-shot newline reader has been removed.

The controller now sets a monotonic absolute evaluation deadline before
allocating the listeners. Child communication and each parent IPC receive
are capped by the remaining budget. Parent and child transaction deadlines
are still independently established; there is no parent-issued common
transaction grant. Error-response sending after an upstream failure is not
yet demonstrated to fit within the remaining evaluation budget. Cleanup has
separate bounded waits, not a guarantee that every operating-system cleanup
operation completes by the evaluation deadline.

Listener, socketpair and thread creation are tracked incrementally. The
namespace tests exercise bind, socketpair, IPC-thread-start and launch
failures, and a successful smoke records owned endpoint, thread, process
group and root cleanup. This is **partial**, not final IPC certification:
additional timeout, failed-close and failed-thread-shutdown tests and
complete deadline enforcement remain required.

The synthetic IPC channel is a parent-owned Unix socketpair for fixed synthetic
JSON requests. It is not an HTTP/HTTPS proxy and cannot carry OpenCode's real
provider transport without a separate adapter. No credential-bearing proxy is
implemented. Real provider networking remains blocked.

## TASK 07B.6R6 deadline and cleanup scope

The controller creates an absolute monotonic deadline before allocation and
caps parent IPC transactions by it. The child maintains independent
send/receive deadlines; no cryptographically trusted shared per-request grant
is claimed. The parent uses the same remaining budget for frame receipt,
synthetic forwarding and every response, including rejections. Partial sends
and fragmented receives do not reset the deadline. A response that cannot be
sent before expiry is not reported as delivered, and the connection is
poisoned. Timeout and interrupted transport are distinct.

Cleanup uses one eight-second grace deadline for process and thread waits and
port probes. It verifies owned process-group absence, thread termination,
descriptor closure, ports and root removal before calculating a passing status.
Failed cleanup or evidence persistence blocks success. Thread and process
diagnostics are not proof of cleanup when the diagnostic itself fails.
Synchronous setup, OS close, process launch and filesystem operations cannot
be preempted by this Python deadline, so a hard wall-clock upper bound for every
operation is not established. No production real-provider timeout enforcement
is claimed.

## TASK 07B.6R7 independent evaluation supervision

The outer controller forks an evaluation process before listener setup and
monitors a bounded report pipe against its own absolute monotonic execution
deadline. The evaluation establishes a new session and signals readiness
before running setup or the namespace launch. It receives the same deadline
for parent IPC transactions. A normally completed evaluation performs its own
cleanup, returns its report, and exits without a termination signal. The outer
controller waits for that direct child, adds supervision evidence, and writes
the final report.

On expiry the controller sends TERM, then KILL if needed, to the evaluation's
verified initial process group, using a separate cleanup grace. It holds the
direct child unreaped while signaling, preventing its PID from being recycled
as a signal target. It observes termination with `waitid` and then reaps the
child. No arbitrary host process enumeration is used. The report distinguishes
verified, failed and unverified cleanup states; forced termination does not
imply that inner thread, socket, root or descendant cleanup was verified.

**The process-ownership acceptance gate remains blocked.** The existing
namespace launcher starts a separate session. If `Popen` creates it but
blocks before returning its PID, the outer controller cannot identify or safely
terminate that launcher or its descendants. A missing PID is not evidence of
absence. `--kill-child` applies when the namespace launcher exits; it does not
prove that the launcher was stopped. The blocked-launch test proves the outer
controller can stop its direct evaluation child without waiting for the mocked
launch to return, not that an unreported launcher in another session is gone.

The controller's own `fork`, synchronous evidence persistence and other
kernel/filesystem operations are not independently bounded. The controller
also cannot force uninterruptible kernel operations to complete. Forking from
a multithreaded host can inherit locked Python or library state. This is a
synthetic Linux fixture, not a production process supervisor. The child and
parent still use independently started transaction deadlines, not a trusted
shared per-request deadline grant. Real provider timeout enforcement and HTTPS
transport remain unimplemented.

OpenCode 2.3.0 requires provider authentication and HTTPS transport that the
current controlled IPC boundary does not provide. A future adapter must bind
one approved provider endpoint, stream responses, verify TLS, isolate
credentials and enforce an egress deny-by-default policy. Until then a
successful synthetic exchange is not proof of real provider connectivity.
