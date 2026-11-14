# Synthetic Worker runtime isolation

**Status: synthetic fixtures only; live Worker blocked.** This is not an
OpenCode launch adapter, production sandbox certification, or authorization.
The launcher accepts a fixed typed `IsolationSpec`, an existing pristine pilot
name, and one of four internal test fixtures. It rejects other executables,
arguments, mount sources, environment keys, resource limits and network modes.
No command strings from a manifest are executed.

## Mechanism and filesystem

On Linux, the launcher uses the installed `/usr/bin/unshare` to create user,
mount, network and PID namespaces. A trusted Python fixture starts within
those namespaces and verifies their identities before proceeding. It makes
the mount tree private, mounts a small tmpfs root, binds only a newly created
pilot-owned synthetic workspace, mounts separate tmpfs HOME and temporary
directories, makes the root read-only and chroots into it. These mounts are
private to the new namespace; no persistent host mounts are made.

The synthetic workspace starts with one fixed file; it is created afresh under
the selected pilot and is **not** the Git repository or an arbitrary caller
path. The pilot's repository must have the exact pristine fixture content,
revision and clean Git status first. The probe checks reading/writing the
workspace, denial of an outside decoy, a symlink escape attempt, and refusal
of writes at the root. The sandbox has no runtime binaries or libraries mounted:
the fixed Python fixture and its imports are already in memory before chroot.
That is sufficient for this test, not for running OpenCode.

The child drops its capability bounding, effective, permitted and inheritable
sets, sets no-new-privileges, and uses CPU, address-space, file-size,
descriptor and core-file limits. The probe checks the configured limits and
actually exceeds the file-size limit. `close_fds=True` closes inherited
descriptors; a deliberately inheritable decoy file descriptor and a duplicate
listener socket are verified closed. Standard streams are controlled pipes.
The process receives a fixed host-side environment; after confinement it
receives only synthetic HOME, TMPDIR and an empty PATH.

The setup code, interpreter, kernel, project code and same-user filesystem are
trusted. This implementation is not a general secure runtime for arbitrary
code: it has no seccomp policy, cgroup limits, hardened mount-source handles,
atomic protection against same-user path substitution, or independent audit.
The trusted fixture can see host paths during setup before chroot. Chroot,
namespaces and a worktree alone are not sufficient to assert adversarial
containment, especially with untrusted same-user processes. No real credentials
or provider configurations are read or copied.

## Network and lifecycle

The network namespace has only loopback; no provider egress is configured. A
pilot-owned listener binds `127.0.0.1` on an ephemeral port. The parent connects
successfully as a positive control; the confined fixture cannot connect to
that listener and cannot inherit its duplicated socket. The real CAO API is
never contacted. This test supports denial of that host-local TCP listener
under these conditions; it does **not** prove a complete CAO API boundary,
including Unix sockets or alternate host services.

Each launch has its own new process session and three-second timeout. Timeout
or interruption sends SIGKILL only to that owned process group and waits for
the `unshare` leader. The PID namespace's init supervises the fixed fixture
child and reports its signal or exit; kernel PID namespace teardown kills
remaining members when init exits. Distinct results
cover fixed program failure, verified fixture-child signal termination,
timeout, setup failure, policy rejection, and cleanup failure. No retries are
performed. If the namespace init itself dies unexpectedly, `unshare` may not
preserve its signal status; this is reported as a setup failure, not success.
The host listener and temporary descriptors are closed. The empty
host-side mountpoint directory is removed after the process exits; workspace
and decoy artifacts remain under the pilot for diagnostics. A cleanup error is
reported instead of success. This is not a verified stop procedure for a real
CAO, tmux or provider process tree.

## Run and interpret

From the project root:

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src
python3.13 -m orches_controller.pilot prepare --name isolation-demo
python3.13 -m orches_controller.pilot isolation-smoke --name isolation-demo
python3.13 -m orches_controller.pilot readiness --name isolation-demo --isolation-smoke
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.13 -m unittest discover -s tests/isolation -v
```

The smoke command returns a sanitized JSON report and exit 0 only for a
successful fixture. The readiness command always exits 1 while live readiness
is blocked. Its isolation dimensions describe **only the current synthetic
probe**, never live authorization. A missing namespace or failed mount,
capability drop or verification fails closed; no host-execution fallback
exists. Namespace-dependent tests explicitly skip when unprivileged namespaces
are unavailable; a skip is not a containment pass.

This implementation was exercised on this WSL2 host with unprivileged
user/mount/network/PID namespaces and tmpfs/bind mounts. WSL versions, kernel
configuration, mount support and namespace policy can differ; there is no
automatic installation, sudo or kernel configuration. A different environment
may be blocked.

## Requirements for a future real Worker

The current no-network fixture cannot perform inference. A later separately
reviewed and tested design must allow only the approved provider endpoint,
isolate authentication without exposing it unnecessarily, and deny CAO API,
other localhost and unrelated network destinations. A filtered proxy or
equivalent may be evaluated, but neither is implemented here.

Before CAO/OpenCode integration, add a real executable and dependency layout,
review workspace mount safety and race resistance, syscall/process containment
and resource control, verify effective CAO/OpenCode configuration and
permissions, isolate credentials and plugins, test exact provider transport and
stop/recovery paths, and obtain independent operator authorization and cost
limits. Production CAO remains 2.5.3; candidate promotion and Worker profile
installation are not authorized by this synthetic result. Reviewer isolation
is a separate trust boundary and remains blocked.
