# Provider Network Isolation

**Status: synthetic boundary implemented; real provider egress blocked.**
TASK 07B.5 implemented a synthetic network isolation boundary and
corrected terminal lifecycle verification weaknesses. No real provider
was contacted. `runtime_allowed` remains `false`.

## Advisory vs enforced networking

**Advisory connection policy** (`AdvisoryNetworkPolicy`): Determines whether a
requested destination is approved. This is a Python-level check that only
constrains cooperative callers. It is NOT OS enforcement.

**Process network boundary** (`ProcessNetworkBoundary`): Uses Linux network
namespaces to prevent a restricted process from bypassing the policy. This
is OS-enforced but not yet fully implemented.

A process that does not call the advisory policy is NOT constrained by it.
Only the process network boundary provides actual isolation.

## Selected network architecture

The boundary uses a **policy-enforced allowlist** model:

- Each runtime component (Worker, Reviewer) gets its own `NetworkBoundary`
  instance with an explicit allowlist of `(host, port)` tuples.
- All destinations not in the allowlist are denied and logged.
- IPv6 is denied by default (no IPv6 endpoints in allowlists).
- CAO management ports (9889, 19889) are always denied.
- No DNS resolution is performed; hostnames are matched literally.
- No redirects are followed; each connection is evaluated independently.
- No connection reuse across different destinations.

## Trust boundaries

| Component | Network access | CAO API access |
| --- | --- | --- |
| CAO server | Loopback only (protected) | N/A (it IS the API) |
| Worker | Allowlisted endpoints only | **Denied** |
| Reviewer | Allowlisted endpoints only | **Denied** |
| Controller | None (orchestration only) | Read-only assessment |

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

The Worker's `NetworkBoundary` never includes CAO management ports (9889, 19889).
Any attempt to connect to these ports is denied and logged. This prevents the
Worker from obtaining CAO management authority through network access.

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
- The boundary is a Python-level policy check, not a kernel-level firewall.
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

- The Python-level policy check can be bypassed by a process that doesn't
  use the `NetworkBoundary` class.
- No kernel-level firewall (iptables/nftables) is configured.
- No seccomp or cgroup restrictions on socket creation.
- The unprivileged namespace provides process isolation but not full
  network isolation at the kernel level.

## Exact missing prerequisites for real inference

1. Kernel-level egress filtering (iptables/nftables) or a proper proxy.
2. Real provider endpoint testing (OpenRouter, NVIDIA).
3. TLS certificate verification for provider endpoints.
4. Credential adapter implementation (operator-approved, scoped).
5. Provider egress policy enforcement at the namespace level.
6. DNS resolution policy (allow only approved provider hostnames).
7. Connection monitoring and audit logging.
8. Rate limiting and cost enforcement at the network level.
