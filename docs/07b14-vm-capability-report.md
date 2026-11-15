# TASK 07B.14 — Isolated Linux VM capability verification

**Status: `BLOCKED_MISSING_VERIFIED_GUEST`.**
**Stage 1: not assessed. No synthetic containment probe was executed.**
`NO_TRUSTED_ISSUER_AVAILABLE` remains in force.
`runtime_allowed: false` · `actual_model_calls: 0`.

> **This is a blocked environment assessment, not a VM test result.** The task
> executed in the existing WSL2 development environment. No operator-supplied
> isolated Linux VM or dedicated Linux host was available or identified. WSL2
> was **not** used as a substitute. No cgroup was created or modified, no test
> process was created, and no containment probe was run. The development-host
> observations below exist only to justify the environment block; they are not
> Stage 1 evidence.

Related decisions: [TASK 07B.13 deployment readiness](07b13-deployment-readiness.md),
[process-containment ADR 07B.9](adr-07b9-process-containment.md), and
[controlled runtime integration](controlled-runtime-integration.md).

## 1. Overall task status

| Item | Result |
| --- | --- |
| Task | TASK 07B.14 — Stage 1 environment and containment-capability verification |
| Baseline commit | `9fc2412a729632c8c5a16df3301c940edb1d436c` |
| Branch | `main` |
| Worktree state before the report | clean |
| Mandatory environment gate | **failed — no verified guest** |
| Read-only inspection | limited to development-host identity and guest-availability evidence |
| Synthetic containment probe | **not run** |
| Cgroups created or modified | none |
| Probe processes, listeners or sockets created | none |
| Stage 1 decision | **not issued** |
| Overall outcome | **`BLOCKED_MISSING_VERIFIED_GUEST`** |
| Worker readiness changed | no |
| `NO_TRUSTED_ISSUER_AVAILABLE` | preserved |
| `runtime_allowed` | `false` |
| `actual_model_calls` | `0` |

This is a valid blocked outcome under the task's environment gate. It is not a
Stage 1 pass, and it is not an evidenced `STAGE_1_NO_GO`: the candidate guest
was never assessed. No requirement in this report was weakened to obtain a
different result.

## 2. Exact assessed environment

### 2.1 Development host observed

| Property | Observed value |
| --- | --- |
| Repository | `/home/cuong/projects/orches-agents` |
| Git revision | `9fc2412a729632c8c5a16df3301c940edb1d436c` on `main` |
| Hostname | `LAPTOP-5QEMECP9` |
| Linux distribution | Ubuntu 22.04.4 LTS (Jammy Jellyfish) |
| Kernel | `5.15.167.4-microsoft-standard-WSL2` |
| Architecture | `x86_64` |
| Init system | systemd 249 (systemd is PID 1) |
| Virtualization detection | `systemd-detect-virt` reports `wsl` |
| Current identity | `uid=1000(cuong)`, `gid=1000(cuong)` |
| Effective capabilities | `CapEff: 0000000000000000`; no `sudo` was used |
| Container markers | no `/.dockerenv` or `/run/.containerenv` |
| WSL marker | `/run/WSL` present; kernel command line includes `WSL_ROOT_INIT=1` |

The current identity is a member of several host groups, including `sudo` and
`docker`. The Docker socket was not present at `/run/docker.sock` or
`/var/run/docker.sock`, and no Docker daemon was contacted. Group membership is
still a host privilege surface and is another reason this environment is not a
dedicated Worker boundary.

### 2.2 Why this host fails the mandatory environment gate

This host is the existing WSL2 development environment, not the target of the
Stage 1 acceptance sequence:

- It runs the Microsoft WSL2 kernel and shares the workstation with the Windows
  host.
- `/mnt/c` is a read-write 9p host share. `/mnt/d` and `/mnt/e` exist as empty
  directories on the root filesystem in this inspection rather than separate
  mounts, and `/usr/lib/wsl/drivers` is a read-only 9p share.
- WSL interop is enabled through the `WSLInterop` binfmt entry, whose
  interpreter is `/init`.
- `/mnt/wslg` and the WSLg mounts expose additional host integration.
- The unified cgroup v2 root is root-owned mode `0555`, is not writable by UID
  1000, and is shared rather than an exclusive delegated subtree.
- TASK 07B.13 already excludes WSL2 as the security boundary; using it here
  would silently substitute the development environment for the required
  guest.

WSL2 is a virtualized Linux environment, but it is not an operator-supplied,
separately controlled guest for this acceptance sequence. It is not a separately
controlled failure domain from the Windows host, has no clean host-share
boundary, and has no usable delegated cgroup v2 subtree for the probe.

### 2.3 Guest-availability check

No guest endpoint, console, access path or operator authorization for a named
guest was supplied in the task prompt or found in the repository documentation
reviewed for this task. The reviewed documentation contains future environment
requirements, not a supplied guest; see
[`07b13-deployment-readiness.md`](07b13-deployment-readiness.md).

No accessible local VM control plane or running VM was identified:

| Check | Observation |
| --- | --- |
| `qemu-system-x86_64`, `virsh`, `VBoxManage`, `vmrun` | not found in the inspected executable search paths |
| QEMU, libvirt or VirtualBox processes | none found by the targeted process-name checks |
| `/run/libvirt/libvirt-sock` and `libvirt-sock-ro` | absent |
| `/dev/kvm` | present as `root:kvm` mode `0660`; the current user is not in the `kvm` group, so it was not accessed |
| WSL/Windows VM inventory | not inspected; no Windows VM management or personal remote-access configuration was opened |

This does not prove that no VM exists on the Windows host. It does establish
that no verified guest was available to this task, and none was inferred or
accessed without operator-supplied details. No VM was provisioned and no
Windows or WSL setting was changed.

### 2.4 Evidence classification

| Class | Meaning in this report |
| --- | --- |
| Observed | Read directly from the development host during this task. |
| Unverified | Static indicators exist, but no behavior was exercised in a verified guest. |
| Not performed | The probe step did not run because the environment gate failed. |
| Assumed | None used to claim a guest, delegation or containment result. |

## 3. Capability inventory

No guest was available, so no guest capability inventory was performed. The
following static indicators from the development host are recorded only to show
why the gate stopped. They must not be read as Stage 1 measurements.

### 3.1 Process and kernel indicators

| Capability | Development-host observation | Status for Stage 1 |
| --- | --- | --- |
| Kernel version and architecture | Linux `5.15.167.4-microsoft-standard-WSL2`, `x86_64` | observed; not a guest |
| `pidfd_open` | Python `os.pidfd_open` exists | static API present; not exercised |
| `pidfd_send_signal` | Python `signal.pidfd_send_signal` exists | static API present; not exercised |
| `close_range` | kernel 5.15 nominally includes it; `/usr/include/linux/close_range.h` exists; Python 3.10 has no `os.close_range` wrapper | not exercised |
| `openat2` | `/usr/include/linux/openat2.h` exists; Python 3.10 has no `os.openat2` wrapper | not exercised |
| Unprivileged user namespaces | `/proc/self/ns/user` exists; `user.max_user_namespaces` is `55899`; `CONFIG_USER_NS=y` | static indicators; creation not attempted |
| PID namespace | `/proc/self/ns/pid` exists; `CONFIG_PID_NS=y` | static indicator; creation not attempted |
| Mount namespace | `/proc/self/ns/mnt` exists; namespace handles and `/usr/bin/unshare` are present | static indicator; creation not attempted |
| Network namespace | `/proc/self/ns/net` exists; `CONFIG_NET_NS=y` | static indicator; creation not attempted |
| Landlock | `CONFIG_SECURITY_LANDLOCK=y` and `/usr/include/linux/landlock.h` exist; `/sys/kernel/security/lsm` was not available | runtime ABI not verified |
| `no_new_privs` | `/proc/self/status` reports `NoNewPrivs: 0`; standard `prctl` interface | support not exercised |
| seccomp | `/proc/self/status` reports `Seccomp: 0`; `CONFIG_SECCOMP=y` | not exercised |

`pidfd` tracks one process; it is not a descendant container. The existence of
a Python API or a kernel build option is not evidence of containment. No
namespace, pidfd, Landlock ruleset, `no_new_privs` transition or descriptor
operation was exercised in this task.

### 3.2 Cgroup v2 indicators

| Property | Observation |
| --- | --- |
| Layout | hybrid: cgroup v2 at `/sys/fs/cgroup/unified`, plus separate v1 controller mounts under `/sys/fs/cgroup/` |
| Unified membership | `/proc/self/cgroup` contains `0::/`; the process is in the unified root |
| cgroup2 mount | `/sys/fs/cgroup/unified` is mounted `rw,nsdelegate` |
| Root directory | `dr-xr-xr-x root root`; `test -w` reports not writable |
| v2 controllers | `cgroup.controllers` is empty |
| Subtree control | `cgroup.subtree_control` is empty |
| Root population | `cgroup.procs` is non-empty; `cgroup.stat` reports `nr_descendants 53` |
| `cgroup.kill` | absent at the unified root; no non-root owned subgroup exists to test |
| `cgroup.events` | absent at the unified root |
| Delegation | no usable delegated v2 subtree identified |
| User systemd | `systemctl --user is-system-running` reports `running`; the user-owned `user@1000.service` directory is in the v1 `name=systemd` hierarchy, not a v2 delegated subtree |

The mount option `nsdelegate` does not by itself grant a user a delegated
subtree. A writable directory would not prove secure delegation either; here
the directory is not even writable. Absence of `cgroup.kill` at the root is not
a conclusion that the kernel lacks it, because the root cgroup is not the
relevant owned subgroup. No cgroup was created, so this report makes no claim
about `cgroup.kill`, `cgroup.events`, controller delegation or migration
prevention in a non-root subgroup.

### 3.3 Filesystem and network indicators

| Area | Observation |
| --- | --- |
| Host-shared filesystems | `/mnt/c` (`9p`, read-write); `/mnt/d` and `/mnt/e` are empty root-filesystem directories, not separate mounts; `/usr/lib/wsl/drivers` (`9p`, read-only) |
| Windows interop | `WSLInterop` binfmt entry is `enabled` with interpreter `/init`; `WSLInterop-late` also present |
| Root filesystem | `/dev/sdc` ext4, 251 GiB, mounted read-write |
| Read-only bind mounts | not tested |
| nftables | `/usr/sbin/nft` exists; kernel build reports `CONFIG_NF_TABLES=y`; no rules were listed or changed and no capability was exercised |
| Network interfaces | `lo`, `eth0`, `tailscale0` |
| Routes | WSL NAT default route via the WSL gateway; no external reachability test was performed |
| Firewall | no rule was read, added or changed |
| Snapshot / recovery | no guest snapshot or restore facility was identified; this host is not a disposable guest |

The WSL host shares and the Tailscale interface are incompatible with the
required host-only, no-host-share target. No external network scan, connection
test, DNS test or firewall modification was performed.

### 3.4 Guest-only properties not assessed

The following required properties were not assessed because no guest existed:
separate controller and Worker UIDs; an exclusive delegated cgroup subtree;
pre-execution membership; descendant containment across `fork()` and
`setsid()`; `cgroup.kill` in an owned subgroup; migration prevention; owned
cleanup; unrelated-process safety; no-host-share filesystem isolation; private
network policy; and snapshot/restore.

## 4. Cgroup delegation evidence

The delegation check is the decisive Stage 1 environment property. The observed
development-host facts are:

- `/proc/self/cgroup` reports unified membership `0::/`.
- The only cgroup2 mount is `/sys/fs/cgroup/unified`; it is mounted read-write
  with `nsdelegate`.
- The cgroup2 root directory is owned by `root:root` and has mode `0555`.
  `test -w /sys/fs/cgroup/unified` fails for UID 1000.
- `/sys/fs/cgroup/unified/cgroup.controllers` is empty.
- `/sys/fs/cgroup/unified/cgroup.subtree_control` is empty.
- `/sys/fs/cgroup/unified/cgroup.procs` is non-empty, and `cgroup.stat` reports
  `nr_descendants 53`; the unified root is shared, not an exclusive container.
- `cgroup.kill` and `cgroup.events` are absent at the root; no non-root subgroup
  was created to test them.
- The one user-owned cgroup directory observed was in the v1 `name=systemd`
  hierarchy, not the unified v2 hierarchy.

**Conclusion:** no usable delegated cgroup v2 subtree was identified. The
current user cannot create a disposable child in the unified hierarchy, cannot
write a child's control files, and cannot establish an exclusive process
container. The `nsdelegate` mount option, the presence of a v2 mount, and a
non-empty `cgroup.procs` do not establish secure delegation. This alone is
sufficient to reject the probe prerequisites; no attempt was made to escalate
with sudo or to alter the host cgroup configuration.

## 5. Synthetic probe eligibility

The task permits at most one controlled, provider-free synthetic probe only if
all of the following are satisfied. They were evaluated before any test process
or cgroup was created.

| # | Requirement | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Guest identity is verified | **FAIL** | The execution host is WSL2; no operator-supplied guest was identified. |
| 2 | Operator explicitly authorized a controlled synthetic test in that guest | **FAIL** | No guest-specific authorization or access path was supplied. The task's conditional authorization is not a substitute. |
| 3 | An exclusive, disposable containment subtree is available | **FAIL** | No guest subtree exists; the WSL2 unified root is shared. |
| 4 | The subtree is writable through legitimate delegation | **FAIL** | The v2 root is root-owned mode `0555`; no writable delegated subtree was found. |
| 5 | The test can be isolated from unrelated processes | **FAIL** | The unified root is shared and contains other processes and descendants; there is no exclusive container. |
| 6 | Cleanup can be supervised independently | **UNVERIFIED** | No owned container or independent supervisor was established. |
| 7 | No sudo, privileged daemon access or host modification is necessary | **NOT APPLICABLE** | No probe environment existed; no sudo or daemon was used, but the condition was not testable. |
| 8 | Failure can be detected without guessing process ownership | **UNVERIFIED** | No owned container, membership record or termination handle exists. |

Because requirements 1–5 fail and 6 and 8 are unverified, the probe was **not
permitted and not executed**. The requirements were not weakened to obtain a
passing result.

**Probe authorization and scope:** none effective. Had a valid guest been
supplied, the intended scope was one harmless synthetic containment group, one
pre-execution membership proof, fork and `setsid()` descendants, a bounded
group stop, an empty post-stop cgroup, an unrelated-process survival check, and
sanitized evidence. No provider, network, credential, CAO or agent session was
in scope.

## 6. Real probe result

No probe was executed.

| Probe property | Result |
| --- | --- |
| Probe start and end | not run |
| Pre-execution cgroup membership | not tested |
| Descendant membership after `fork()` | not tested |
| `setsid()` behavior | not tested |
| Additional forked descendant | not tested |
| Bounded group termination | not tested |
| `cgroup.kill` or equivalent owned-group stop | not tested |
| Post-stop cgroup population | not tested |
| Test-owned listener or socket survival | not tested |
| Unrelated-process safety | not tested |
| Cleanup evidence | not produced |
| Timeout or forced-stop result | not applicable; no probe ran |

No timeout, non-empty cgroup, survivor or cleanup state is reported as a
success. No synthetic process was created, so there is no process-containment
result to claim.

## 7. Process ownership and cleanup evidence

- No cgroup directory was created, removed or written.
- No process was placed in a containment cgroup.
- No test workload, `fork()`, `setsid()` child, listener, socket, pipe or
  namespace was created for containment.
- No signal was sent to any process; `cgroup.kill`, `killpg` and `kill` were not
  used.
- No unrelated CAO, tmux, provider or host process was inspected for
  termination or signaled.
- No firewall, route, mount, WSL or Windows setting was changed.
- The only processes started were ordinary read-only diagnostic commands
  (`uname`, `id`, `cat`, `stat`, `ls`, `findmnt`, `ip`, `pgrep`, `python3` for
  static API checks, and similar). They exited normally and are not containment
  evidence.
- No owned resource required cleanup because no owned container was created.
  This is an absence of a probe, not evidence of successful cleanup.

## 8. Missing requirements

| Area | Missing requirement | Effect |
| --- | --- | --- |
| Verified guest | An operator-supplied isolated Linux VM or dedicated Linux host, separate from WSL2 and the Windows host | Blocks the entire Stage 1 assessment |
| Guest authorization | Operator authorization for one provider-free probe in that specific guest | Blocks probe execution |
| Cgroup delegation | Exclusive unified cgroup v2 subtree owned by the test UID, with a writable child and an ownership record | Blocks pre-execution membership and containment |
| Termination mechanism | Verified `cgroup.kill` (or another reviewed owned-group stop) in a non-root subgroup | Blocks descendant termination evidence |
| Exclusivity | No unrelated members; migration out of the subtree prevented; membership proved from kernel metadata | Blocks containment and unrelated-process safety |
| Independent cleanup | Separate cleanup supervision, empty-population proof, listener/socket closure and retained evidence | Blocks a passing probe |
| Identity separation | Dedicated non-root test UID and controller/Worker separation in the guest | Required for the target environment; not assessed |
| Filesystem boundary | No 9p/drvfs/virtiofs host shares, no Windows interop, disposable guest storage | WSL2 cannot satisfy this |
| Network boundary | Host-only management network and no unintended egress path | WSL2 NAT and Tailscale are not the required boundary |
| Snapshot / recovery | Documented guest snapshot and tested restore/rollback | Not available in the assessed environment |
| Stage 1 evidence | Pre-execution membership, descendant membership, `setsid()` behavior, termination, empty cgroup, unrelated-process safety and cleanup records | All missing because no probe ran |

None of these gaps is a Python-library defect that should be fixed by changing
the production supervisor. They require an operator-supplied environment and a
separately authorized probe.

## 9. Stage 1 decision

**Decision: `BLOCKED_MISSING_VERIFIED_GUEST`.**

Stage 1 was **not assessed**. This is not `STAGE_1_GO`, and it is not an
evidenced `STAGE_1_NO_GO`; the latter would require an acceptable guest whose
containment properties were actually tested. The mandatory environment gate
failed before any probe step.

| Decision field | Value |
| --- | --- |
| Overall task outcome | `BLOCKED_MISSING_VERIFIED_GUEST` |
| Stage 1 | not assessed |
| Synthetic probe | not run |
| Process containment evidence | none |
| Worker readiness | unchanged; no-go |
| `NO_TRUSTED_ISSUER_AVAILABLE` | preserved |
| `runtime_allowed` | `false` |
| `actual_model_calls` | `0` |

A future `STAGE_1_GO` would establish only synthetic process containment in the
assessed guest. It would not authorize a live Worker, a provider request, an
issuer, Stage 2 or any other acceptance stage. Each later stage still requires
its own task, evidence and explicit operator authorization.

## 10. One bounded next step

**Operator action: supply one existing or disposable isolated Linux guest and
authorize one provider-free probe in it; then rerun TASK 07B.14 in that guest.**

The minimal guest properties are:

- a local VM or dedicated Linux host with its own kernel, separate from the
  active WSL2/Windows development environment;
- unified cgroup v2 with systemd, and a pre-provisioned exclusive subtree
  delegated to a dedicated non-root test UID;
- a writable child cgroup, readable `cgroup.procs`/`cgroup.events`, and a
  verified `cgroup.kill` or other reviewed owned-group termination mechanism;
- no 9p/drvfs/virtiofs host shares, no Windows interop, and a host-only
  management network;
- a documented snapshot/restore path and no need for sudo during the probe;
- an unrelated controlled process that can be observed without being signaled;
- explicit operator authorization for the one synthetic probe, with no
  OpenCode, credential or provider request.

Do not provision the VM from this repository, do not install OpenCode, do not
create credentials, and do not begin Stage 2. The next task is the same Stage 1
verification, in a guest that satisfies the gate.

## 11. Verification of this task

### Commands and checks performed

- Read `AGENTS.md`, the TASK 07B.13 readiness plan, the process-containment ADR,
  the controlled-runtime integration record, `containment_capabilities.py`, and
  the existing namespace/supervisor tests.
- Inspected `git status --short`, `git rev-parse --abbrev-ref HEAD` and
  `git rev-parse HEAD`; the branch is `main` and the baseline commit is
  `9fc2412a729632c8c5a16df3301c940edb1d436c`.
- Collected read-only host metadata with `uname`, `/etc/os-release`, `id`,
  `systemd-detect-virt`, `/proc/version`, `/proc/self/cgroup`,
  `/proc/self/mountinfo`, `findmnt`, `stat`, `ls`, `cat`, `ip -brief link`,
  `ip route`, `pgrep`, `timedatectl`, `df`, `capsh --print` and
  `/proc/self/status`.
- Checked Python's static `pidfd`/`close_range`/`openat2` API indicators and the
  relevant kernel build configuration through `/proc/config.gz`.
- Checked `/dev/kvm` permissions, VM control executables, VM processes and
  libvirt sockets without contacting a daemon or opening `/dev/kvm`.
- Checked the WSL 9p mounts, WSL interop binfmt entry and container markers.
- Did **not** create a cgroup, namespace, test process, listener or socket.
- Did **not** run `scripts/doctor.sh`; its current implementation reads local
  Codex configuration and invokes CAO configuration diagnostics.
- Did **not** run the namespace/supervisor test suite. No code or test utility
  changed, and the integration tests would create namespaces/processes, which
  the failed environment gate forbids.
- Did **not** execute OpenCode, Codex, CAO, a provider CLI, an agent session or
  any model request.
- Did **not** read credentials, personal AI configuration, authentication
  stores or SSH private keys.
- Did **not** install packages, use sudo, contact the Docker daemon, change
  firewall rules, provision a VM or change WSL/Windows settings.
- Ran `git diff --check` and a local Markdown-link check after writing this
  report; the results are recorded below.
- Scanned this report for credential-shaped values and secret markers.

### Results

- `git diff --check`: exit 0 with no output. The new report is untracked, so a
  separate `git diff --no-index --check /dev/null <report>` was also run; it
  produced no whitespace diagnostics. Its exit status 1 is the expected
  difference from `/dev/null`, not a whitespace failure.
- Markdown local links: all relative links in this report resolve to existing
  repository files.
- Secret scan: no credential values, provider tokens, private keys or
  authentication-store contents were found.
- `git status --short` after the report: only
  `docs/07b14-vm-capability-report.md` is new. No code, configuration, test or
  runtime state changed.

### Files changed

- `docs/07b14-vm-capability-report.md` (new documentation only).

No production process supervision, profile, contract, test or runtime state was
altered. No Git commit, push, branch, reset, rebase, merge or pull request was
performed. The active CAO/tmux environment was not started, stopped or
modified.
