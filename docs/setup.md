# Setup and Environment Baseline

This document records the environment audited in Phase 01 and the planned
installation procedure for later phases. Nothing in the "Future setup" section
has been executed.

Audit date: **2026-11-14**  
Host: **Ubuntu 22.04.4 LTS on WSL2**, kernel `5.15.167.4-microsoft-standard-WSL2`

## 1. Environment audit

| Component | Detected | Status | Notes |
| --- | --- | --- | --- |
| WSL / Linux | Ubuntu 22.04.4 LTS, WSL2 | PASS | Supported layout for CAO and tmux. |
| Git | 2.34.1 | PASS | Repository initialized on `main`. |
| Python (default `python3`) | 3.10.12 | WARN | Below CAO's documented 3.11+ requirement. Do not change the system Python. |
| Python (compatible) | 3.14.10 at `~/.local/bin/python3.14`; 3.13.0 at `/usr/bin/python3.13` | PASS | A CAO-compatible runtime is available. |
| uv | 0.13.8 | PASS | Required for CAO installation. |
| uvx | 0.13.8 | PASS | Available alongside uv. |
| tmux | 3.2a | **FAIL** | CAO requires 3.3+. Must be upgraded before TASK 02. |
| Node.js | 22.23.4 | PASS | Meets OpenCode's Node 18+ requirement. |
| npm | 10.9.9 | PASS | Available for Node-based CLI installation. |
| OpenCode CLI | 2.3.0 | PASS | Worker provider. CAO marks OpenCode support experimental. |
| Codex CLI | 0.167.0 | PASS | Reviewer provider. |
| Claude Code CLI | 2.1.126 | PASS | Planner provider. |
| GitHub CLI | 2.104.0 | PASS | Optional in Phase 01; needed for later PR work. |
| AWS CLI | 2.32.7 | PASS | Optional; CAO is local-first and does not require it. |
| CAO (`cao` / `cao-server`) | Not installed | WARN | Expected before TASK 02. |
| Provider availability | 3 of 3 target CLIs | PASS | CAO requires at least one authenticated provider. |

Authentication was **not** inspected. No credential files, environment values,
or account state were read.

### Version sources

| Requirement | Minimum | Source |
| --- | --- | --- |
| Python | 3.11+ | CAO README. PyPI 2.5.4 metadata says `>=3.10`; this project follows the stricter README requirement. |
| tmux | 3.3+ | CAO README and provider guides. |
| Node.js | 18+ | CAO OpenCode provider guide. |
| Git | Any maintained version | Required for worktrees; no stricter CAO minimum verified. |
| uv | Current release | CAO installation instructions. |

## 2. Current blockers

The environment is not ready to install CAO yet:

1. **tmux 3.2a is too old.** CAO requires 3.3+. Ubuntu 22.04's package is
   older than that, so TASK 02 must choose a reviewed upgrade path.
2. **CAO is not installed.** This is expected and is the purpose of TASK 02.
3. **Default Python is 3.10.12.** This does not block installation because
   Python 3.13/3.14 is available, but CAO must be installed with an explicit
   compatible interpreter. The system Python must remain unchanged.

Git, uv, Node.js, and all three provider CLIs are present.

## 3. Python runtime strategy

Do not replace or upgrade `/usr/bin/python3`. Use `uv` with an explicit
interpreter so CAO gets an isolated, supported runtime:

```bash
# Planned for TASK 02; not run in Phase 01.
uv tool install --python 3.13 "cli-agent-orchestrator==2.5.4"
```

`uv tool` installs console scripts into the user's tool directory without
modifying the system interpreter. If the pinned version cannot use Python 3.13,
select another verified 3.11+ interpreter and record the reason.

The exact CAO version must be confirmed in TASK 02. The PyPI release observed
during this audit was 2.5.4; the project documentation may describe a newer
`main` branch.

## 4. Future setup procedure

The following is a plan, not a record of completed work. Commands must be
re-verified against the installed versions before execution.

### 4.1 Upgrade tmux to 3.3+

Options to evaluate in TASK 02:

- build a current tmux from source and install it in a controlled location;
- use a maintained package source that provides 3.3+;
- review CAO's published `tmux-install.sh` before using it, because it may
  invoke `sudo`, a package manager, or a source build.

Requirements:

- `tmux -V` must report 3.3 or later in the same shell that will run CAO.
- The upgrade must be reversible and documented.
- Existing user tmux sessions must not be killed during the upgrade.
- No system Python change is permitted.

### 4.2 Install CAO

Preferred reproducible path:

```bash
uv tool install --python 3.13 "cli-agent-orchestrator==2.5.4"
cao --help
```

Alternative, if the pinned release lacks a required fix:

```bash
uv tool install --python 3.13 \
  git+https://github.com/awslabs/cli-agent-orchestrator.git@main --upgrade
```

Record the exact version, source, interpreter, and install date in this
document. Verify that both `cao` and `cao-server` resolve from the intended uv
tool environment.

### 4.3 Validate the local server without launching agents

```bash
cao-server        # leave running in a dedicated terminal
curl -fsS http://localhost:9889/health
```

Then stop the server cleanly. Do not launch a provider agent during TASK 02;
that would require authentication and may incur paid usage.

### 4.4 Provider authentication (later, manual)

Authentication is performed by each provider CLI, outside this repository:

- Claude Code: follow the provider's login/setup flow (for example,
  `claude setup-token`, as documented by CAO).
- Codex: `codex login`.
- OpenCode: follow OpenCode's authentication documentation.

Never print tokens, paste them into prompts, or store them in the repository.
Verify only that the CLI reports an authenticated state, without emitting the
credential.

### 4.5 Re-run the doctor

```bash
bash scripts/doctor.sh
```

TASK 02 is not complete while a FAIL remains. WARN results must be explained.

## 5. CAO data and configuration locations

These paths are outside the repository and must not be committed:

| Path | Purpose |
| --- | --- |
| `~/.aws/cli-agent-orchestrator/` | CAO home: settings, SQLite state, logs, profiles, skills, workflows. |
| `~/.aws/cli-agent-orchestrator/agent-context/` | Installed agent-profile copies by default. |
| `~/.aws/cli-agent-orchestrator/logs/terminal/` | Terminal snapshots and scrollback on teardown. |
| `~/.aws/opencode/` | CAO-managed OpenCode configuration, separate from the user's personal OpenCode config. |

CAO creates its home and log directories with owner-only permissions. Terminal
logs can contain sensitive output; treat them as confidential and apply
redaction before sharing.

`CAO_HOME_DIR` can relocate CAO's data tree, but some provider directories such
as `~/.aws/opencode` do not follow it. All CAO processes must resolve the same
home.

## 6. Provider-specific notes

### Claude Code (Planner)

- CAO enforces allowed/denied tools with native Claude Code flags.
- CAO's default launch bypasses permission prompts. A Planner profile should
  use a restricted tool list and an appropriate `permissionMode` (for example,
  `plan`) rather than the default bypass.
- CAO removes Claude Code's own agent-messaging and worktree tools from
  restricted profiles so orchestration stays inside CAO.

### OpenCode (Workers)

- CAO support is experimental.
- CAO supports OpenCode v1 and v2; v2 uses the Mini interface and requires
  `--standalone` internally. Verify the installed generation before creating
  profiles.
- Permissions are written at `cao install` time. `cao launch --yolo` is a no-op
  for OpenCode; changing permissions requires reinstalling the profile.
- A project-local `opencode.json` can override CAO's managed tool wiring.
  Avoid conflicting project configuration.
- The first launch in a fresh CAO OpenCode config directory may install plugin
  dependencies and take several seconds.

### Codex (Reviewer)

- CAO launches Codex with `--yolo` by default, which disables Codex's sandbox.
- For a read-only Reviewer, use a named Codex profile. Example future file
  `~/.codex/cao_reviewer.config.toml`:

  ```toml
  sandbox_mode = "read-only"
  approval_policy = "never"
  ```

  Reference it from the agent profile with `codexProfile: cao_reviewer`.
- Do not use `allowedTools: ["*"]` or `cao launch --yolo` for the Reviewer;
  either forces the bypass back on.
- Interactive approval modes are unsuitable for unattended CAO terminals.

## 7. Doctor script

```bash
bash -n scripts/doctor.sh   # syntax check
bash scripts/doctor.sh      # read-only diagnostics
```

Exit status:

- `0`: no FAIL results, possibly WARN results.
- `1`: at least one FAIL result.

The doctor checks only command presence and versions. It does not read auth
state, environment variable values, or credential files, and it does not
install or modify anything.

## 8. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Doctor reports tmux FAIL | Ubuntu package is 3.2a | Upgrade to 3.3+ in TASK 02 before installing CAO. |
| `cao` not found after install | uv tool bin directory not on `PATH` | Check `uv tool dir --bin` and add it to the shell path; do not edit global scripts silently. |
| CAO server port already in use | Another `cao-server` is running | Stop it cleanly; only one server may own a given `CAO_HOME_DIR`. |
| OpenCode worker stays blank on first launch | Plugin dependencies are installing | Wait up to the provider initialization timeout; check the pane. |
| Codex worker asks for approval | Interactive approval policy | Use a non-interactive `codexProfile`; CAO cannot answer approval prompts. |
| Agent cannot see a file outside its worktree | Worktree path differs from main checkout | Provide the worker's own worktree path, not the operator's path. |

## 9. Security notes

- Keep `cao-server` bound to localhost. Default installations have
  authentication disabled.
- Do not run untrusted agents with production cloud credentials.
- Do not treat a Git worktree as a sandbox.
- Rotate a credential first if it is exposed; history rewriting is not a
  substitute for rotation.
- Review provider logs before sharing them; terminal output may contain
  sensitive repository content or tokens.
