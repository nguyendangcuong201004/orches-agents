# Candidate CAO startup hardening and contained health test

**Status: provider-free candidate health lifecycle verified; live pilot still
blocked.** TASK 07B.3's startup blockers were resolved well enough to run
**one** real `cao-server` start → `/health` → shutdown inside a private
namespace, with no agent, provider CLI, MCP server, session or model request.
This does not certify upstream authenticity, dependency security, or AI
orchestration. `runtime_allowed` remains `false`.

## Actual startup call graph

Audited from the pinned source
(`src/cli_agent_orchestrator/api/main.py`, `lifespan`), not from documentation.
`uvicorn` binds the socket only after the whole lifespan startup block returns,
so every component below runs **before** `/health` can answer:

1. `setup_logging()` writes `$CAO_HOME_DIR/logs/cao_<ts>.log`.
2. `install_access_log_redaction()` is pure.
3. `server_lock.acquire_server_lock()` flocks `$CAO_HOME_DIR/server.lock`
   (deliberately has **no** escape hatch).
4. Workflow-approval posture resolution reads `settings.json`.
5. `init_telemetry()` is a no-op unless `OTEL_SDK_DISABLED=false`.
6. `init_db()` creates the SQLite schema and runs recovery sweeps.
7. `warn_reserved_installed_profiles()`, deferred-init and initial-delivery
   recovery, `seed_default_skills()` (writes `$CAO_HOME_DIR/skills`).
8. `reconcile_memory_startup()` (memory repair under `$CAO_HOME_DIR/memory`).
9. `PluginRegistry().load()` discovers the `cao.plugins` entry-point group,
   imports each module and awaits `setup()`.
10. Decision engine, settings watcher, then background tasks:
    `flow_daemon`, `status_monitor`, `log_writer`, `inbox_service`,
    OpenCode inbox poller, inbox reconciliation, ephemeral sweep.
11. Background threads: `cleanup_old_data`, `cleanup_expired_memories`,
    workflow retention, ephemeral startup sweep.
12. `get_backend()` lazily builds `TmuxBackend`/`TmuxClient`; no tmux server
    is started until a session is created.

The machine-readable record is
[`config/candidate-startup-inventory.json`](../config/candidate-startup-inventory.json):
21 components with phase, pre-HTTP timing, import behavior, filesystem writes,
subprocess use, network use, database mutations, background tasks, agent-launch
potential, shutdown behavior, disable control and containment requirement.

## Built-in event plugins

All five `cao.plugins` entry points belong to the CAO distribution itself; no
third-party entry point is installed. Each is imported at startup and its
`setup()` is empty, but "empty setup" is not "harmless":

| Plugin | Import-time modules | Real behavior |
| --- | --- | --- |
| `codex_memory` | memory gateway, atomic file | writes an `AGENTS.md` block on `post_create_terminal` for codex |
| `claude_code_memory` | memory gateway, atomic file | same, for claude |
| `kiro_cli_memory` | memory gateway, atomic file | writes Kiro steering files on terminal creation |
| `event_log_publisher` | event log, SSE bus | observer-only; gated off unless AG-UI surface enabled |
| `mcp_apps` | config service | registers MCP-app surfaces only in the MCP process |

`CAO_AGENT_PLUGINS_ENABLED` gates only the agent-plugin management API; it does
not disable this registry. `CAO_MCP_APPS_ENABLED` and `agui_surface_enabled`
are default-off. There is **no supported global disable** for the registry or
for `flow_daemon`; the policy therefore uses Option B (contained startup with
an exact allowlist) rather than inventing a switch.

## Policy

- Exact allowlist of the five built-in plugin names; any additional
  `cao.plugins` or `cao.deciders` entry point fails the gate.
- `flow_daemon` is the only component that can launch agent work; it is
  contained by a fresh database with no flows, no profiles, no network egress,
  and only disposable writable paths.
- `OTEL_SDK_DISABLED=true` and no `CAO_MCP_APPS_ENABLED`/AG-UI variables are
  set, so telemetry and MCP-app surfaces stay off.
- No `codex`, `opencode`, `claude`, MCP server or provider binary is on the
  sandbox `PATH`, and the health request never creates a session or terminal.

## Dependency and interpreter integrity

Three claims are now reported separately and are **not** interchangeable:

| Claim | Result | Meaning |
| --- | --- | --- |
| Installed-file integrity | **verified** | all 8,849 sha256-listed files across 118 `RECORD` files match; no missing, mismatched, unsupported-hash or symlinked package files; the install is not editable |
| Artifact/source provenance | **partially verified** | origin URL, clean source SHA `f31e616…`, the recorded wheel `4691c0fc…`, the `cao_workflow` package, the `cao-server` wrapper and all 118 name/version pins match. This is a local pin, not an upstream signature |
| Dependency security review | **unverified** | no vulnerability scan was run; the inventory includes network, MCP, keyring and JWT packages |

The interpreter is a symlink to `/usr/bin/python3.13`, the venv has
`include-system-site-packages = false`, the stdlib is present, there is no
`.pth`, no venv `sitecustomize`/`usercustomize`, and the only system
`sitecustomize.py` is a root-owned **empty** file. Interpreter **bytes** and the
full stdlib `site` import chain remain locally pinned only, not attested
against an upstream build — recorded as `unverified`, not as a pass.

## Candidate-specific filesystem boundary

[`src/orches_controller/runtime/sandbox_child.py`](../src/orches_controller/runtime/sandbox_child.py)
runs as PID 1 inside `unshare --user --map-root-user --mount --net --pid
--fork --kill-child=KILL`. It:

- makes the mount tree private and mounts a fresh tmpfs root;
- binds host `/usr`, `/lib`, `/lib64`, `/bin`, `/sbin` read-only, executable
  (`nosuid,nodev`, **without** `noexec`, because the interpreter and shared
  libraries must run), and the candidate `venv` writable-at-mount-level;
- binds the candidate `source` read-only **and** `noexec`;
- mounts fresh private `proc`, minimal `/etc/{passwd,group}` and `ld.so.cache`;
- creates tmpfs-only writable `tmp`, `cao`, `home`, `xdg-*`, `codex`, `work`;
- chroots, then clears the environment to a fixed 14-key allowlist.

No host home, active CAO state, `~/.aws`, credential store, unrelated
repository or existing tmux socket is reachable inside the chroot. The
verified `OPENCODE_CONFIG_DIR` resolves to `/home/.aws/opencode` — inside the
disposable tree — instead of the real 9p path.

Known limitation: the candidate venv is writable at mount level (its Python is
a symlink whose host target must stay executable), so a hostile server could
write inside its own venv. The namespace, read-only source, tmpfs-only data
paths, tiny writable surface and single start make that an accepted residual
risk for a **provider-free** health test — not for a live agent run.

## Network and health

- Only `lo` exists in the namespace; it is brought up with an ioctl and the
  init refuses to continue otherwise.
- The server binds `127.0.0.1:19889` with an evaluation-only port.
- Egress is checked against non-routable `192.0.2.1`; a successful connect
  fails the run.
- The host namespace cannot reach `127.0.0.1:19889` (verified separately:
  `ECONNREFUSED`) because the listener lives only in the private netns.
- One `GET /health` request, no retries; response must be HTTP 200 with
  `status=ok`, `service=cli-agent-orchestrator`, `terminal_backend=tmux`.
- Server identity is proven from **inside** the namespace: exact argv
  (`/venv/bin/python /venv/bin/cao-server --host 127.0.0.1 --port 19889
  --terminal tmux`), `/proc/<pid>/exe` = `/usr/bin/python3.13`, and the full
  14-key environment. Port uniqueness alone is never used as identity.

## Process and tmux ownership

The namespace init `setsid`s and forks exactly one child, keeps the exact pid,
and stops only that child's process group (`SIGTERM`, 10 s grace, then
`SIGKILL`). After shutdown it re-probes the endpoint and requires it to be
unreachable. It also verifies that no tmux process or `tmux-*` socket appeared
during the health-only run (no session was created). There is no broad
`pkill`/`killall` and no interaction with the active CAO or any unrelated tmux
server.

## Verified result

`python3.13 -m orches_controller.runtime candidate-health --name <layout>`
returned `status: passed` with `candidate_started: true`, `cleanup: verified`,
all 13 dimensions `verified` (`namespace_support`, `candidate_identity`,
`dependency_integrity`, `startup_policy`, `filesystem_isolation`,
`network_isolation`, `process_environment`, `server_identity`,
`health_response`, `shutdown`, `post_stop_denial`, `tmux_ownership`,
`fresh_cao_state`), `runtime_allowed: false`, `actual_model_calls: 0`,
`provider_processes_started: 0`, `agent_sessions_created: 0`. A post-run check
found no surviving `cao-server`, `unshare` or sandbox init process. Evidence is
stored once at `<layout>/logs/candidate-health.json`.

The fresh CAO home contained `server.lock` and a valid SQLite database, and no
`agent-store`, proving the disposable home was used rather than production.

## What this does not prove

- A healthy `/health` is **not** orchestration: no session, terminal, profile,
  Worker, Reviewer or model call was exercised.
- Upstream provenance, dependency vulnerability status, and interpreter bytes
  remain unverified.
- The chroot is a controlled boundary, not an audited adversarial sandbox: no
  seccomp/cgroup policy, and the candidate venv stays writable.
- Provider egress, credential provisioning, effective Worker/Reviewer
  configuration, human approval, cost enforcement and live rollback are all
  still absent.

## Remaining live blockers

Implement and verify: a provider-egress policy that allows only the approved
inference endpoint while denying CAO/local services; operator-approved
credential isolation; real OpenCode Worker containment and first-run plugin
behavior; Reviewer effective MCP/plugin/hook isolation, authentication and
read-only enforcement; an authenticated, expiring, one-use human approval
record; enforced cost ceilings; and a tested stop/rollback for a real
CAO+provider process tree. The Supervisor remains unnecessary for the
three-call pilot.

TASK 07B.4 completed this step: see [candidate-terminal-lifecycle.md](candidate-terminal-lifecycle.md).

Next step: a separately authorized provider integration test (still no model call) to validate storage, terminal lifecycle and tmux
ownership against the same boundary, before any provider integration.
