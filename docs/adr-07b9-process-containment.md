# ADR: Process containment for a future Worker

**Decision: `NO_SAFE_RUNTIME_AVAILABLE`**
**Scope: offline feasibility, not live Worker authorization.**

## Problem and observed environment

The existing synthetic process-group supervisor cannot reliably own a launcher
before PID publication, track descendants that call `setsid()`, or prove tree
termination after its direct child exits. See
[controlled-runtime-integration.md](controlled-runtime-integration.md).

On the inspected WSL2 host, Linux `5.15.167.4-microsoft-standard-WSL2` has a
hybrid hierarchy: cgroup v2 at `/sys/fs/cgroup/unified`, plus separate v1
controller mounts. `/proc/self/cgroup` reports unified membership `/`. The v2
mount is mounted read-write, but its root is owned by root, mode `0555`, and
not writable by this user. Its `cgroup.controllers` is empty; `cgroup.kill`
is absent **at that directory**. This does not prove the kernel lacks
`cgroup.kill` in another cgroup, or that no delegation exists anywhere. No
usable delegation was established. No cgroup was created or modified.

User systemd reports running, but a usable delegated v2 subtree was not
demonstrated. A Docker CLI was found, but no daemon was contacted and its
privilege boundary is unknown; a rootful daemon would grant a substantially
privileged host control boundary. Podman, nerdctl, crun and runc were not found
in the inspected executable search locations. CLI absence is not an exhaustive
search of the host. Python's pidfd APIs are present and opening a pidfd for the
current process succeeded; this tracks one process, not descendants. No
independent descendant container or safe membership enumeration was verified.

## Alternatives and selection criteria

`verified_available`, `unavailable`, `unverified`, and
`requires_operator_setup` refer to local evidence, not general Linux promises.

| Criterion | Delegated cgroup v2 | Rootless OCI | Existing process groups |
| --- | --- | --- | --- |
| Ownership independent of PID publication | Possible with pre-execution membership; **unverified** | Runtime-specific; **unverified** | **unavailable** for the observed separate-session race |
| Track forks and `setsid()` | Kernel cgroup membership can do so if escape/migration is prevented; **unverified** locally | Depends on effective cgroup configuration; **unverified** | **unavailable** for session escape |
| Stop owned tree | `cgroup.kill` or another reviewed mechanism; **unverified** | Runtime and cgroup dependent; **unverified** | Cooperative known group only |
| Protect unrelated processes | Exclusive, validated owned subtree required; **unverified** | Runtime and ownership dependent; **unverified** | Known direct child/group only; reuse and detached processes remain risks |
| Unrestricted host privilege unnecessary | Proper delegation can avoid it; **requires_operator_setup** | Rootless Podman **unavailable** in inspected locations; Docker daemon boundary **unverified** | Available for cooperative fixtures, not a security boundary |
| Disposable directories | Compatible in principle; **unverified** for Worker | Compatible in principle; **unverified** | Synthetic fixture demonstrated; live runtime **unverified** |
| Strict network/filesystem isolation | Requires separately verified namespaces/mounts; **unverified** | Runtime configuration and enforcement **unverified** | Not provided by process groups |
| Independently supervised launch | Possible with trusted broker and pre-execution barrier; **unverified** | Runtime-specific; **unverified** | Current `fork()`/launcher gap remains |
| Verifiable cleanup | Needs empty owned subtree, termination and resource evidence; **unverified** | Runtime-specific; **unverified** | Direct child and cooperative group only |
| Actually available for safe Worker | **requires_operator_setup** or further independent verification | **unverified**; no suitable rootless runtime found | **unavailable** as secure Worker containment |

A cgroup is not a filesystem or network sandbox. A rootless container without
verified descendant containment is not sufficient. Cgroup migration must be
prevented for the untrusted process, including by denying writable cgroup
control files and access to host management sockets. File presence, directory
writability or a runtime executable alone does not establish trusted
delegation or safe cleanup. No controlled containment probe was run because no
genuinely usable owned boundary was established.

## Narrow future supervision design

Subject to separate authorization and independent review, use a trusted
controller and a pinned fresh-interpreter supervisor, not Python code after
`os.fork()` in a potentially multithreaded controller. The operator or trusted
manager first provisions an exclusive delegated subtree and validates its
ownership, mount identity and access. A trusted supervisor holds directory
handles for it and creates a unique evaluation cgroup. A trusted helper enters
that cgroup and proves membership before an explicit readiness handshake
permits namespace setup and, only later, untrusted execution. If creation or
handshake blocks, an independently supervised deadline closes the gate and
targets the already-owned container; no test-only PID witness is a trust
mechanism. An atomic kernel-assisted placement may be considered if actually
available and reviewed. The helper must not expose cgroup migration privileges.

The supervisor keeps stable handles and pidfds for direct children where
available, verifies identities before signaling, and never treats a pidfd as
tree ownership. Membership is established through the owned cgroup, not a
post-launch PID list. On deadline it terminates only the validated owned
subtree, verifies cgroup population is zero and relevant resources are gone,
then reaps direct children; inaccessible state or lingering members blocks
cleanup. `setsid()` must be included in a synthetic behavioral probe. Reaping
one child or observing one vanished PID is never tree-cleanup evidence.
Namespaces, mounts, credential isolation, network policy, and resource limits
need separate enforcement and tests.

The trusted final writer uses bounded, sanitized structured evidence and an
exclusive-create report path; it records failed, unavailable and forced-stop
evidence without secrets or untrusted output, and never overwrites a previous
report. Failure to persist blocks success. A fresh interpreter still requires
safe controller-side process creation; synchronous startup or uninterruptible
kernel operations do not have an absolute wall-clock guarantee.

## Prerequisites and next step

Obtain an operator-controlled, verifiably delegated cgroup v2 subtree or
independently evaluate a suitable rootless runtime; neither is authorized by
this ADR. Then run one separately approved, disposable, provider-free probe of
pre-execution membership, fork/`setsid()` escape resistance, group-wide stop,
unrelated-process safety and complete cleanup. Do not install or launch a real
Worker. `runtime_allowed` remains false and `actual_model_calls` remains zero.
