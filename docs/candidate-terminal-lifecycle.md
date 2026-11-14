# Candidate tmux Backend and Terminal Lifecycle

**Status: provider-free tmux backend lifecycle verified; live pilot still
blocked.** TASK 07B.4 verified that the pinned CAO candidate's tmux backend
can create a session, run a fixed synthetic terminal, verify input/output,
and clean up — all inside a private Linux namespace, with no provider or model
call. `runtime_allowed` remains `false`.

## Candidate backend interfaces used

| Interface | Source | Safety classification |
| --- | --- | --- |
| `TmuxBackend.create_session()` | `backends/tmux_backend.py:68` | Safe provider-free infrastructure |
| `TmuxBackend.kill_window()` | `backends/tmux_backend.py:137` | Safe provider-free infrastructure |
| `TmuxBackend.kill_session()` | `backends/tmux_backend.py:92` | Safe provider-free infrastructure |
| `TmuxBackend.get_history()` | `backends/tmux_backend.py:185` | Safe provider-free infrastructure |
| `TmuxClient.create_session()` | `clients/tmux.py:1198` | Safe provider-free infrastructure |
| `TmuxClient.list_sessions()` | `clients/tmux.py:2031` | Safe provider-free infrastructure |
| `TmuxClient.session_exists_strict()` | `clients/tmux.py:2444` | Safe provider-free infrastructure |
| `TmuxBackend.send_keys()` | `backends/tmux_backend.py:154` | Safe (synthetic input only) |

## Why ordinary session creation is excluded

The ordinary `create_session()` path in `services/session_service.py` invokes
`create_terminal()`, which initializes a CLI provider. We do NOT call
`POST /sessions`, `cao launch`, `cao assign`, or `cao handoff`. The test
uses `TmuxBackend.create_session()` directly with a fixed synthetic terminal
command, not a provider CLI. This is a tmux-backend test, not a CAO-managed
agent-session test.

## tmux executable and socket policy

- The chroot binds the host's tmux 3.7c binary over `/usr/bin/tmux`.
- `TMUX_TMPDIR` is set to `/tmp` (disposable tmpfs inside the namespace).
- No connection to any existing host tmux server (private mount/PID namespace).
- No inherited `TMUX` environment variable.
- No personal tmux configuration (`~/.tmux.conf` is not mounted).
- The tmux server is started by CAO's `TmuxClient` (via `libtmux.Server()`).

## Synthetic terminal contract

The synthetic terminal (`src/orches_controller/runtime/synthetic_terminal.py`)
is a fixed Python program that:
1. Emits `SYNTHETIC_TERMINAL_READY\n` on stdout.
2. Reads one line from stdin.
3. If the input is `SYNTHETIC_INPUT\n`, emits `SYNTHETIC_RESPONSE_OK\n`.
4. Otherwise exits with code 1.
5. Performs no network access, no credential access, no provider initialization.
6. Spawns no additional processes.

Inside the namespace, the terminal runs via inline Python (`python -c "..."`)
because the project source is not mounted inside the chroot.

## Input/output verification

1. The pane's captured output is checked for `SYNTHETIC_TERMINAL_READY`.
2. `SYNTHETIC_INPUT` is sent via `tmux send-keys`.
3. The pane's captured output is checked for `SYNTHETIC_RESPONSE_OK`.
4. `backend.get_history()` is called to verify output extraction.

## Process and session ownership

- The namespace init forks exactly one CAO server child with `setsid`.
- The tmux server is started by CAO's `TmuxBackend` (not by us directly).
- The synthetic session name is `cao-terminal-test` (starts with `cao-` prefix).
- After cleanup, no CAO sessions remain (`CAO_SESSIONS:0`).
- The tmux server process may still be alive (exit-empty is off), but no
  evaluation-owned sessions remain.

## Cleanup and rollback

1. `backend.kill_window()` kills the window (and the synthetic terminal).
2. `backend.kill_session()` kills the session.
3. CAO server is stopped via `SIGTERM` to the process group.
4. Post-stop endpoint is verified unreachable.
5. No CAO sessions remain.

## Verified result

`terminal-smoke` returned `status: passed` with all 13 dimensions verified:
- `namespace_support`, `candidate_identity`, `dependency_integrity`,
  `startup_policy`, `filesystem_isolation`, `network_isolation`,
  `process_environment`, `server_identity`, `health_response`, `shutdown`,
  `post_stop_denial`, `tmux_ownership`, `fresh_cao_state`
- Plus tmux-specific: `tmux_version`, `tmux_backend_init`,
  `tmux_session_create`, `tmux_window_create`, `tmux_synthetic_terminal`,
  `tmux_ready_marker`, `tmux_input_output`, `tmux_history_capture`,
  `tmux_session_terminate`, `tmux_server_stop`
- `runtime_allowed: false`, `actual_model_calls: 0`,
  `provider_processes_started: 0`, `agent_sessions_created: 0`

## What remains unverified

- Real CAO-managed agent sessions (requires provider initialization).
- Provider terminal initialization (Codex, OpenCode, Claude, Kiro).
- CAO database terminal records (not created in this test).
- Upstream provenance and dependency security review.
- Provider egress policy and credential provisioning.
- Human approval and cost enforcement.

## Remaining live AI blockers

1. Provider egress policy (approved inference endpoint only, deny CAO/local).
2. Operator-approved credential isolation.
3. Real OpenCode Worker containment and first-run plugin behavior.
4. Reviewer effective MCP/plugin/hook isolation, authentication, read-only enforcement.
5. Independent, expiring, one-use human approval record.
6. Enforced cost ceilings, zero retries, no paid fallback.
7. Tested stop/rollback for real CAO + provider process tree.
8. Upstream provenance & dependency vulnerability review.

Next step: separately authorized provider integration with a real model call,
only after all blockers above are resolved.

## TASK 07B.5R2 tmux readiness correction

A complete successful terminal lifecycle now requires `tmux_server_stop` in
addition to session termination. Server stop is verified by process and socket
identity, not solely by the "no server running" text.
