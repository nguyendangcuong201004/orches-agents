# Setup and Environment Baseline

This document records the environment audited in Phase 01, the components
installed in TASK 02, and the agent profiles configured in TASK 03. It also
records the procedure to reproduce, verify, and roll back that setup.

Installation date: **2026-11-14**

Host: **Ubuntu 22.04.4 LTS on WSL2**, kernel `5.15.167.4-microsoft-standard-WSL2`

## 1. Environment baseline

| Component | Detected | Status | Notes |
| --- | --- | --- | --- |
| WSL / Linux | Ubuntu 22.04.4 LTS, WSL2 | PASS | Supported layout for CAO and tmux. |
| Git | 2.34.1 | PASS | Repository initialized on `main`. |
| Python (system `python3`) | 3.10.12 | WARN | Intentionally unchanged. Below CAO's documented 3.11+, so CAO does not use it. |
| Python (CAO runtime) | 3.13.0 at `/usr/bin/python3.13` | PASS | Used only inside CAO's uv tool environment. |
| uv | 0.13.8 | PASS | Installed CAO into an isolated tool environment. |
| uvx | 0.13.8 | PASS | Available alongside uv. |
| tmux (active) | 3.7c at `~/.local/bin/tmux` | PASS | User-local build; CAO requires 3.3+. |
| tmux (system) | 3.2a at `/usr/bin/tmux` | Preserved | Untouched and shadowed by `~/.local/bin`. |
| Node.js | 22.23.4 | PASS | Meets OpenCode's Node 18+ requirement. |
| npm | 10.9.9 | PASS | Available for Node-based CLI installation. |
| OpenCode CLI | 2.3.0 | PASS | Worker provider (TASK 04). CAO marks OpenCode support experimental. |
| Codex CLI | 0.167.0 | PASS | Supervisor and Planner provider. |
| Claude Code CLI | 2.1.126 | Installed | Optional; not part of the active architecture. |
| GitHub CLI | 2.104.0 | PASS | Optional; needed for later PR work. |
| AWS CLI | 2.32.7 | PASS | Optional; CAO is local-first and does not require it. |
| CAO | 2.5.3 | PASS | Pinned uv tool installation. |
| CAO data directory | `~/.local/state/orches-agents/cao` | PASS | ext4, mode `0700`, owner-owned; pinned by `CAO_HOME_DIR`. |
| Provider availability | 3 of 3 target CLIs | PASS | CAO requires at least one authenticated provider. Authentication was not checked. |

Authentication was **not** inspected or changed. No credential files,
environment values, or account state were read.

### Version sources

| Requirement | Minimum | Source |
| --- | --- | --- |
| Python | 3.11+ | CAO README. PyPI metadata says `>=3.10`; this project follows the stricter README requirement. |
| tmux | 3.3+ | CAO README and provider guides. |
| Node.js | 18+ | CAO OpenCode provider guide. |
| Git | Any maintained version | Required for worktrees; no stricter CAO minimum verified. |
| uv | Current release | CAO installation instructions. |
| CAO | 2.5.3 exactly | Project pin for TASK 02. |
| Codex CLI | Current installed release | `codexProfile` resolution differs between releases; re-verify after an upgrade. |

## 2. Installation record

Sections 2.1–2.3 record the TASK 02 installation as it was run. Since TASK 03,
CAO commands must be wrapped with `scripts/cao-env.sh` to resolve the relocated
home (section 3). Section 2.4 records the TASK 03 configuration change.

No system package was installed, no `sudo` command was used, and the system
Python was not modified. All new components are user-scoped and reversible.

### 2.1 tmux 3.7c

Ubuntu 22.04 provides tmux 3.2a, which is below CAO's 3.3+ requirement. The
project builds a pinned upstream release into the user's home directory and
leaves `/usr/bin/tmux` in place.

**Source and provenance**

- Release: <https://github.com/tmux/tmux/releases/tag/3.7c>
- Asset: `tmux-3.7c.tar.gz`
- SHA-256: `7c60cae9a0e25288e2e24750aafc9e8800fc7fd4555e447e1b29ee4201cfb3bf`
- The checksum was verified against the digest published by the GitHub release
  API for the asset.

**Build dependencies**

The build needs libevent and ncurses headers. They were obtained without
installing system packages:

- `libevent-dev` 2.1.12-stable-1ubuntu0.2
- `libncurses-dev` 6.3-2ubuntu0.3

Both `.deb` files were downloaded with `apt-get download` from the signed
Ubuntu archive and extracted with `dpkg-deb -x`; they were **not** installed.
Headers were copied to `~/.local/opt/tmux-3.7c/deps/include`. Linker names in
`~/.local/opt/tmux-3.7c/deps/lib` point to the runtime libraries already
present on Ubuntu 22.04:

- `libevent_core-2.1.so.7.0.1`
- `libncursesw.so.6`, `libncurses.so.6`, `libtinfo.so.6`

The release tarball ships a generated `cmd-parse.c`, so bison/yacc is not
required. `YACC=true` satisfies the configure check and the generated parser is
used as shipped. `PKG_CONFIG=/bin/false` prevents a Windows `pkg-config` found
on this WSL2 `PATH` from being consulted.

**Dependency staging**

```bash
PREFIX="$HOME/.local/opt/tmux-3.7c"
WORK="$(mktemp -d)"
mkdir -p "$WORK/debs" "$WORK/root" "$PREFIX/deps/include" "$PREFIX/deps/lib"

cd "$WORK/debs"
apt-get download libevent-dev libncurses-dev
cd "$WORK"
for deb in debs/*.deb; do dpkg-deb -x "$deb" root; done

cp -a root/usr/include/. "$PREFIX/deps/include/"
ln -sf /usr/lib/x86_64-linux-gnu/libevent_core-2.1.so.7.0.1 "$PREFIX/deps/lib/libevent_core.so"
ln -sf /usr/lib/x86_64-linux-gnu/libncursesw.so.6 "$PREFIX/deps/lib/libncursesw.so"
ln -sf /usr/lib/x86_64-linux-gnu/libncurses.so.6 "$PREFIX/deps/lib/libncurses.so"
ln -sf /usr/lib/x86_64-linux-gnu/libtinfo.so.6 "$PREFIX/deps/lib/libtinfo.so"
```

Adjust the `.so` target names if the host's runtime library versions differ.

**Build and install**

```bash
cd "$WORK"
curl -fsSLO https://github.com/tmux/tmux/releases/download/3.7c/tmux-3.7c.tar.gz
sha256sum tmux-3.7c.tar.gz   # compare with the recorded digest
tar -xzf tmux-3.7c.tar.gz
cd tmux-3.7c

YACC=true ./configure \
  --prefix="$PREFIX" \
  CPPFLAGS="-I$PREFIX/deps/include -I$PREFIX/deps/include/ncursesw" \
  LDFLAGS="-L$PREFIX/deps/lib -Wl,-rpath,$PREFIX/deps/lib" \
  PKG_CONFIG=/bin/false
make -j"$(nproc)"
make install

ln -sf "$PREFIX/bin/tmux" "$HOME/.local/bin/tmux"
```

**PATH selection**

`~/.local/bin` already appeared before `/usr/bin` in the interactive PATH, so
no shell startup file was changed. `~/.local/bin/tmux` resolves to
`~/.local/opt/tmux-3.7c/bin/tmux`. A fresh Zsh login shell was verified to
resolve the same binary and report 3.7c.

**Smoke test**

A disposable session was created on a unique socket with user configuration
disabled, then destroyed:

```bash
SOCK="orches-t02-$(date +%s)-$$"
tmux -L "$SOCK" -f /dev/null new-session -d -s smoke 'sleep 60'
tmux -L "$SOCK" list-sessions
tmux -L "$SOCK" display-message -p 'tmux=#{version} session=#{session_name}'
tmux -L "$SOCK" kill-server
```

The test reported `tmux=3.7c session=smoke`; only that socket was removed.
Existing tmux sessions and `~/.tmux.conf` were not read, altered, or killed.

### 2.2 CAO 2.5.3

CAO was installed from PyPI
(<https://pypi.org/project/cli-agent-orchestrator/2.5.3/>) with an explicit
Python 3.13 interpreter and an exact version pin:

```bash
uv tool install --python 3.13 "cli-agent-orchestrator==2.5.3"
```

- PyPI wheel published for this platform:
  `cli_agent_orchestrator-2.5.3-py3-none-manylinux_2_28_x86_64.whl`
- uv tool environment:
  `~/.local/share/uv/tools/cli-agent-orchestrator`
- Isolated interpreter:
  `~/.local/share/uv/tools/cli-agent-orchestrator/bin/python` (Python 3.13.0)
- Executables installed into `~/.local/bin`:
  `cao`, `cao-server`, `cao-mcp-server`, `cao-ops-mcp-server`

Verified results:

```text
$ cao --version
cao, version 2.5.3

$ uv tool list
cli-agent-orchestrator v2.5.3
- cao
- cao-mcp-server
- cao-ops-mcp-server
- cao-server

$ python3 --version
Python 3.10.12
```

`cao --help` and `cao-server --help` both execute successfully. The server help
was used to verify the `--host` and `--port` flags before starting the service.
`cao update` was **not** run; the installation must stay pinned.

### 2.3 Server and Web UI validation

Port 9889 was free and no CAO server was running before the test. The server
was started in the background with explicit localhost binding:

```bash
cao-server --host 127.0.0.1 --port 9889
```

This matches the installed defaults (`127.0.0.1:9889`) and avoids binding to
`0.0.0.0`.

Health check:

```bash
curl -fsS http://127.0.0.1:9889/health
```

Recorded response:

```json
{"status":"ok","service":"cli-agent-orchestrator","terminal_backend":"tmux","components":{"cao":"ok","herdr":"unavailable","claude":"ok"}}
```

The `claude` value reports CLI presence only. It is not an authentication check.

Web UI checks:

- `GET /` returned `200 OK` with `content-type: text/html; charset=utf-8` and
  the title `CLI Agent Orchestrator`.
- `/assets/index-DBqfY6SW.js` returned `200` (`text/javascript`, 830585 bytes).
- `/assets/index-D_B1r3Bw.css` returned `200` (`text/css`, 36617 bytes).
- `/favicon.svg` returned `200`.
- `ss` showed the listener only on `127.0.0.1:9889`.
- Windows-to-WSL2 forwarding was tested with
  `/mnt/c/Windows/System32/curl.exe http://localhost:9889/health`; it returned
  the same health JSON.

No graphical browser was opened. Visual rendering is therefore **not**
verified; the checks above are HTTP-level only.

After validation, the server process was sent `SIGTERM`, shut down cleanly, and
port 9889 was confirmed free. No provider agent was launched, no account was
connected, and no paid AI request was made.

### 2.4 TASK 03 runtime relocation and profiles

TASK 03 made four changes outside the repository. No package was installed, no
`sudo` was used, and no provider authentication was touched.

**1. Secure CAO home.**

```bash
mkdir -p -m 700 "$HOME/.local/state/orches-agents/cao"
. scripts/cao-env.sh      # exports CAO_HOME_DIR
bash scripts/cao-env.sh home
```

Result: `CAO_HOME_DIR=/home/cuong/.local/state/orches-agents/cao`,
`mode=700`, `fs=ext4` (`/dev/sdc`). The previous CAO home under `~/.aws` is
untouched and unused by the pinned configuration.

**2. Codex profile layers.**

```bash
bash scripts/cao-env.sh codex-install
```

Installs `profiles/codex/*.config.toml` into `~/.codex/` with mode `0600` via a
temporary file and an atomic rename. Only the two project-owned files are
written.

**3. Agent profiles.**

```bash
bash scripts/cao-env.sh cao install ./profiles/supervisor.md
bash scripts/cao-env.sh cao install ./profiles/planner.md
bash scripts/cao-env.sh cao profile list
```

`cao profile list` reports both with `source local`. Installed copies live in
`$CAO_HOME_DIR/agent-store/`. `cao install --help` still mentions
`~/.aws/cli-agent-orchestrator/.env`; that text is cosmetic and does not reflect
the relocated home. The effective path is `$CAO_HOME_DIR/.env`.

**4. Custom Planner role.**

```bash
bash scripts/cao-env.sh cao config set agents.roles.planner '["fs_read","fs_list"]'
```

CAO's built-in roles do not include `planner`. A project-defined role avoids
using `role: reviewer`, whose default grant includes `@cao-mcp-server`. That
would hand the Planner orchestration tools if its explicit allowlist were ever
dropped. CAO writes the custom role to both `agents.roles` and the legacy
top-level `roles` key in `settings.json`; both contain the same list.

**Validation.** `cao profile validate` exits 0 for both files. The Planner emits
one advisory warning because `planner` is not a built-in role; the doctor
resolves that warning against `cao config get agents.roles` and reports a PASS
only when the role is actually defined.

**Launch-command inspection.** The command CAO would send to tmux was inspected
without starting a session, by calling the installed provider's command builder
directly. Both profiles produce `codex --profile <name> --model gpt-6.1-terra`
with the expected `model_reasoning_effort` and **no** `--yolo`. The Supervisor
receives the four `cao-mcp-server` overrides; the Planner receives none.

**No Codex model request was made.** All Codex checks used `debug models`,
`debug prompt-input`, `mcp list`, and `sandbox`, none of which bill an inference
request. One free-tier OpenCode probe was attempted separately to test the
Worker model; it returned HTTP 429 and produced no output, so no model
output was observed. See [model-routing.md](model-routing.md).

### 2.5 TASK 04 Worker profile and OpenCode investigation

**Created:** `profiles/worker.md`. Nothing was installed. No OpenCode inference
request was made.

**Profile contents.**

```yaml
name: worker
role: developer
provider: opencode_cli
model: "opencode/deepseek-v4.1-flash-free#max"
allowedTools: [fs_*, execute_bash]
```

No `mcpServers`, and no `@cao-mcp-server`. The reason is in
[model-routing.md §4.3](model-routing.md#43-the-worker-gets-no-cao-orchestration-tools):
CAO grants MCP tools per server, so that entry would also authorize `assign`,
`handoff`, and the `workflow_*` dispatch tools.

**`fs_*` rather than `fs_read` + `fs_write`.** CAO derives its valid tool
vocabulary from `ROLE_TOOL_DEFAULTS`, which contains `fs_*` but not `fs_write`.
Listing `fs_write` produces `[warn] allowedTools entry 'fs_write' is not in
CAO's recognized vocabulary` even though it translates to the same permission
set. `fs_*` validates cleanly and produces the identical translation.

**Validation.**

```bash
bash scripts/cao-env.sh cao profile validate profiles/worker.md
# ✓ profiles/worker.md: valid
```

**Launch-command inspection, no session.** Calling CAO's
`OpenCodeCliProvider._build_launch_command` with the Worker profile yields:

```text
OPENCODE_CONFIG=~/.aws/opencode/opencode.json OPENCODE_CONFIG_DIR=~/.aws/opencode \
OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MOUSE=1 \
OPENCODE_DISABLE_TERMINAL_TITLE=1 OPENCODE_CLIENT=cao TERM=xterm-256color \
opencode --agent worker --model 'opencode/deepseek-v4.1-flash-free#max'
```

`resolve_launch_model(None, profile)` returns the profile's `model` unchanged,
so no fallback model exists anywhere in the chain. `shlex.join` quotes the model
string; the shell strips the quotes, so `--model` receives the identifier with
`#max` intact. CAO does not parse or rewrite it.

**Permission translation, verified against the installed translator.** The
resolved allowlist `["fs_*", "execute_bash"]` becomes:

| allowed | denied |
| --- | --- |
| `read`, `glob`, `grep`, `edit`, `write`, `bash`, `skill`, `todowrite` | `task`, `question`, `webfetch`, `websearch`, `codesearch` |

**OpenCode configuration isolation: investigated, not achieved.** CAO 2.5.3 has
no supported way to relocate `OPENCODE_CONFIG_DIR`. The examination:

| Check | Result |
| --- | --- |
| Is it an env-overridable constant? | No. `constants.py` computes `Path.home() / ".aws" / "opencode"`. |
| Does CAO inherit `OPENCODE_CONFIG_DIR` from the environment? | No. Exporting it and importing `cli_agent_orchestrator.constants` still reports `~/.aws/opencode`. CAO then *sets* the variable itself at launch. |
| Does `CAO_HOME_DIR` move it? | No. |
| Is there a `cao config` key? | No. `agents.dirs` has `kiro_cli`, `claude_code`, `codex`, `cao_installed`. |
| Does upstream `main` fix it? | No. Same hardcoded constant. |
| Is the target directory safe? | No. `~/.aws` is a 9p symlink; the mount lacks `metadata`, so modes are not stored. `~/.aws/credentials` reports `777`. |

Because no documented mechanism exists, the install was **not** performed. The
alternatives — a symlink under `~/.aws`, patching CAO, monkey-patching the
provider, or exporting `HOME` for the server (which would also relocate
`~/.codex`) — were all rejected as out of scope or unsafe.

An additional finding: OpenCode reads credentials from its **data** directory
(`~/.local/share/opencode/auth.json`, mode `0600`), not from
`OPENCODE_CONFIG_DIR`. Moving `OPENCODE_CONFIG_DIR` alone would not isolate
credentials; `XDG_DATA_HOME` would have to move too.

**OpenCode generation mismatch: investigated, not worked around.** The installed
CLI is v2.3.0. Its root command rejects the flags CAO passes:

```text
$ opencode --agent worker
ERROR: Unrecognized flag: --agent in command opencode
$ opencode --model foo/bar
ERROR: Unrecognized flag: --model in command opencode
```

Running CAO's exact command under a real TTY (`script`) fails identically. v2
requires `opencode mini --standalone --agent … --model …`. CAO 2.5.3's provider
hardcodes `["opencode"]` with no `mini`/`--standalone` handling, and its status
detector expects v1's `ctrl+p commands` footer, whereas v2 renders
`ctrl+p menu`. Upstream `main` has the v2 path; the published 2.5.3 and 2.5.4
wheels do not.

**TASK 04 changes were limited to:**

- creating `profiles/worker.md`;
- extending `scripts/doctor.sh` with Worker checks.

No files were written outside the repository. `~/.aws/opencode` was not created,
`~/.aws` was not modified, no CAO package file was touched, and no provider
authentication was changed.

### 2.6 TASK 05 Reviewer

Installed `profiles/reviewer.md` with `bash scripts/cao-env.sh cao install
./profiles/reviewer.md` and installed its named layer with
`bash scripts/cao-env.sh codex-install`. Local `reviewer` shadows the CAO
built-in. The store copy and all three installed layer copies match their
repository sources; layers have mode `0600`. Supervisor and Planner sources and
installed copies were unchanged; the Worker remains uninstalled.

Schema validation, resolved `fs_read`/`fs_list` permissions, explicit
`gpt-6.1-terra`/`xhigh`, and the built command were checked without starting a
session. The command uses `--profile orches_reviewer` without `--yolo` or
injected MCP overrides. A no-inference sandbox test read `README.md`, denied a
disposable repository write with `EROFS`, and denied socket creation with
`EPERM`; the host could connect to the test listener. Approval-policy behavior,
model behavior, and actual review independence were not tested.

Absence of injected MCP overrides does not prove the runtime has no MCP
servers: base Codex configuration and CAO plugins can supply them, and MCP
subprocesses may run outside the sandbox. A synthetic test showed that an empty
`mcp_servers` map does not clear inherited servers. Audit effective inherited
configuration before authorizing a session; total delegation and automatic
network denial remain unverified. The Reviewer contract is documented in
[review-contract.md](review-contract.md).

### 2.7 TASK 06 preflight

No runtime was upgraded or agent launched. The v2 implementation was traced to
upstream commit `f31e6163042f23407c129ddeb9657168878fe31d`; it is a candidate
for later evaluation, not an installed or approved upgrade, and still uses the
hardcoded OpenCode root. A synthetic Codex MCP test confirmed that an empty map
does not clear a base server. Actual effective Reviewer MCP capabilities were
not inspected because diagnostics may expose sensitive configuration.
Reviewer live use remains blocked. Isolation options and a reversible migration
plan are in [compatibility-remediation-plan.md](compatibility-remediation-plan.md).

## 3. Start, stop, and access

All CAO commands must resolve the pinned runtime directory. Wrap them:

```bash
scripts/cao-env.sh cao-server --host 127.0.0.1 --port 9889
```

### Foreground

```bash
scripts/cao-env.sh cao-server --host 127.0.0.1 --port 9889
```

Stop with `Ctrl-C` in the same terminal. Do not kill unrelated processes.

### Background

```bash
nohup scripts/cao-env.sh cao-server --host 127.0.0.1 --port 9889 \
  > "$HOME/.local/state/cao-server.log" 2>&1 &
echo $! > "$HOME/.local/state/cao-server.pid"

# Later:
kill -TERM "$(cat "$HOME/.local/state/cao-server.pid")"
```

Keep server logs outside the repository.

### Health and dashboard

```bash
curl -fsS http://127.0.0.1:9889/health
ss -ltnp | grep ':9889'
```

Open <http://localhost:9889> in a Windows browser. WSL2 normally forwards
localhost to the Linux VM; this was verified at the HTTP level with Windows
`curl.exe`. If the browser cannot connect, test the same URL with `curl.exe`
before changing any firewall or networking configuration.

CAO's HTTP API is local and unauthenticated by default. Treat access to port
9889 as operator access. Never bind it to `0.0.0.0` or expose it through a
tunnel without adding authentication.

## 4. Reproducing the setup

1. Confirm `~/.local/bin` precedes `/usr/bin` on `PATH`.
2. Build and link tmux 3.7c as described in section 2.1, or install a verified
   tmux 3.3+ release by another reviewed method.
3. Verify `command -v tmux`, `type -a tmux`, and `tmux -V`.
4. Install CAO only with the pinned command in section 2.2.
5. Verify `uv tool list`, `cao --version`, `cao --help`, and
   `cao-server --help`.
6. Create the secure CAO home and install the Codex layers and agent profiles:

   ```bash
   bash scripts/cao-env.sh home
   bash scripts/cao-env.sh codex-install
   bash scripts/cao-env.sh cao install ./profiles/supervisor.md
   bash scripts/cao-env.sh cao install ./profiles/planner.md
   bash scripts/cao-env.sh cao install ./profiles/reviewer.md
   bash scripts/cao-env.sh cao config set agents.roles.planner '["fs_read","fs_list"]'
   ```

7. Start the server with explicit localhost binding through
   `scripts/cao-env.sh`, check `/health`, and confirm the dashboard assets load.
8. Run `bash scripts/doctor.sh`; resolve any FAIL and explain every WARN.

## 5. Uninstall and rollback

These steps remove only components installed by this project. They do not touch
provider CLIs, provider authentication, `/usr/bin/tmux`, or user tmux sessions.

```bash
# Remove the three project-owned Codex layers.
rm -f "$HOME/.codex/orches_supervisor.config.toml"
rm -f "$HOME/.codex/orches_planner.config.toml"
rm -f "$HOME/.codex/orches_reviewer.config.toml"

# Remove the installed CAO profiles (or use 'cao profile remove <name>').
rm -f "$HOME/.local/state/orches-agents/cao/agent-store/supervisor.md"
rm -f "$HOME/.local/state/orches-agents/cao/agent-store/planner.md"
rm -f "$HOME/.local/state/orches-agents/cao/agent-store/reviewer.md"

# Remove CAO and its isolated environment (also removes its four entry points).
uv tool uninstall cli-agent-orchestrator

# Remove the user-local tmux build and its PATH entry.
rm "$HOME/.local/bin/tmux"
rm -rf "$HOME/.local/opt/tmux-3.7c"
```

The CAO home is **not** removed by the uninstall. It contains local session
state and logs; inspect it and obtain operator approval before deleting it:

```bash
# Only after review, and only when no CAO process is running:
rm -rf "$HOME/.local/state/orches-agents/cao"
```

Do not delete `~/.local/state/orches-agents/backups/` until the corresponding
configuration changes have been accepted; the backup is the only record of the
pre-change `~/.codex/config.toml`.

After removing the tmux symlink, `tmux` resolves to the preserved Ubuntu 3.2a.
CAO will then fail its tmux requirement, so remove CAO first or keep tmux until
CAO is no longer needed.

No `.zshrc` or other shell startup change was made, so there is no PATH change
to revert.

## 6. CAO data and configuration locations

CAO's data directory was relocated in TASK 03. The active home is:

| Path | Purpose |
| --- | --- |
| `~/.local/state/orches-agents/cao/` | Active CAO home (ext4, mode `0700`, owner-owned). |
| `~/.local/state/orches-agents/cao/db/` | Local session/terminal state. |
| `~/.local/state/orches-agents/cao/logs/` | Server logs and terminal snapshots. |
| `~/.local/state/orches-agents/cao/logs/terminal/` | Terminal snapshots and scrollback on teardown. |
| `~/.local/state/orches-agents/cao/agent-store/` | Installed agent profiles (`supervisor.md`, `planner.md`, `reviewer.md`). |
| `~/.local/state/orches-agents/cao/settings.json` | CAO settings, including the custom `planner` role. |
| `~/.local/state/orches-agents/backups/` | Timestamped backups taken before TASK 03 edits. |
| `~/.codex/<name>.config.toml` | Named Codex profile layers (`orches_supervisor`, `orches_planner`, `orches_reviewer`), mode `0600`. |
| `~/.aws/opencode/` | **Deferred exception, still unresolved.** CAO-managed OpenCode configuration. The path is hardcoded in CAO 2.5.3 (`constants.OPENCODE_CONFIG_DIR`) with no environment override and does **not** follow `CAO_HOME_DIR`. On this host it is a 9p mount where POSIX modes are not stored. Not created; the Worker was not installed. |
| `~/.local/share/opencode/` | Personal OpenCode data: `auth.json` (mode `0600`), the session database, and logs. **Shared with any CAO-managed OpenCode process**, which is a further reason the Worker was not installed. |

`CAO_HOME_DIR` relocates the CAO data tree. All CAO processes must resolve the
same value, so the project pins it in one place:

```bash
. scripts/cao-env.sh                    # export CAO_HOME_DIR into the shell
scripts/cao-env.sh cao profile list     # or wrap a single command
```

Sourcing the file works in Bash and zsh. In zsh, `source scripts/cao-env.sh`
exports `CAO_HOME_DIR` for that shell.

**Why the move happened:** CAO's default home, `~/.aws/cli-agent-orchestrator`,
resolves through the `~/.aws` symlink to `/mnt/c/Users/Admin/.aws`, which is the
Windows 9p filesystem. CAO requests `0700` but the observed mode there is
`0777`. The new home is on `/dev/sdc` (ext4) and reports `0700`.

**Why `~/.aws` was not changed:** repointing or restructuring `~/.aws` would
affect unrelated AWS tooling outside the project's scope. The exception is
recorded rather than fixed. CAO 2.5.3 defines
`OPENCODE_CONFIG_DIR = Path.home() / ".aws" / "opencode"` as a module constant,
so an OpenCode profile will create it there regardless of `CAO_HOME_DIR`. Until
that is resolved, do not store credentials in `~/.aws/opencode` and treat any
CAO-managed OpenCode config there as world-readable (`~/.aws` is mode `0777` on
this host).

**TASK 03 changes were limited to:**

- creating and populating `~/.local/state/orches-agents/cao`;
- installing `profiles/{supervisor,planner}.md` into its `agent-store/`;
- writing `agents.roles.planner` in its `settings.json`;
- writing `~/.codex/orches_supervisor.config.toml` and
  `~/.codex/orches_planner.config.toml`.

`~/.codex/config.toml` was **not** modified. It is byte-identical to
`~/.local/state/orches-agents/backups/codex-config.toml.20261114T041323Z`; this
was verified with `cmp`.

Terminal logs can contain sensitive repository output. Treat them as
confidential and redact before sharing.

## 7. Provider-specific notes

### Codex (Supervisor, Planner and Reviewer)

The three profiles use the Codex provider. All rely on a **named Codex
profile layer** for their security floor, because CAO otherwise launches Codex
with `--yolo`, which disables Codex's own sandbox.

**How the layer works (Codex CLI 0.167.0):** `codex --profile <name>` resolves
to `$CODEX_HOME/<name>.config.toml` (default `~/.codex/`). The project keeps the
repository copies in `profiles/codex/` and installs them with:

```bash
bash scripts/cao-env.sh codex-install
```

Each layer contains no credentials and sets only:

```toml
sandbox_mode = "read-only"
approval_policy = "never"
web_search = "disabled"
```

`sandbox_mode` and `approval_policy` are the enforced controls. `web_search` is
accepted by Codex (invalid values are rejected), but its effect could not be
observed through `codex debug prompt-input`, which lists only harness tools; do
not cite it as a verified control.

**Do not use the legacy `[profiles.<name>]` table form** in
`~/.codex/config.toml`. Codex 0.167.0 rejects it with:

```text
Error: --profile `p2` cannot be used while ... contains legacy `profile = "p2"` or `[profiles.p2]` config
```

That is why `~/.codex/config.toml` was left untouched and the layers live in
separate files.

**Agent-side references:**

| Agent profile | Field | Layer file |
| --- | --- | --- |
| `profiles/supervisor.md` | `codexProfile: orches_supervisor` | `~/.codex/orches_supervisor.config.toml` |
| `profiles/planner.md` | `codexProfile: orches_planner` | `~/.codex/orches_planner.config.toml` |
| `profiles/reviewer.md` | `codexProfile: orches_reviewer` | `~/.codex/orches_reviewer.config.toml` |

Reasoning effort is set per agent in the profile's `codexConfig`
(`model_reasoning_effort`), not in the shared layers, so the agents can
differ without duplicating the security floor.

**Verified behavior (no model request):**

- `codex --profile <name> sandbox -- <cmd>` runs a command under the profile's
  sandbox. Writing to `/tmp` or to the repository fails with
  `Read-only file system`; reading `README.md` succeeds; external curl calls
  fail to resolve the host.
- Re-running with `-c 'sandbox_mode="workspace-write"'` allows the write, which
  confirms the read-only result comes from the layer rather than a global
  default.
- `codex --profile <name> sandbox` with no command panics (`No command
  specified to execute`); always pass a command.
- CAO's built launch command contains `--profile orches_supervisor` (or
  `orches_planner`) and no `--yolo`.
- The Supervisor receives four `mcp_servers.cao-mcp-server.*` overrides; the
  Planner receives none.

`web_search = "disabled"` is accepted by Codex, but its effect is not observable
through `debug prompt-input`; it is not counted as a verified control.
`approval_policy = "never"` is present and checked by the doctor, but no
approval-triggering action was executed, so its runtime effect is unverified.

**Never** put `"*"` in `allowedTools`. CAO treats it as yolo mode, launches
`codex --yolo`, and discards the named profile. The doctor fails on a wildcard
allowlist.

The orchestration MCP server is launched by Codex outside the sandbox. That is
what allows the read-only Supervisor to delegate; do not "fix" a delegation
failure by relaxing the sandbox.

### OpenCode (Worker — profile written, not installed)

- CAO support is experimental, and CAO 2.5.3's provider is **v1 only**. It
  launches `opencode --agent <id> --model <m>`; OpenCode v2 requires
  `opencode mini --standalone --agent <id> --model <m>`. The installed CLI is
  **2.3.0 (v2)**, so this pair cannot work. Upstream CAO `main` added the v2
  path; the published 2.5.3 and 2.5.4 releases did not.
- CAO's published `docs/opencode-cli.md` documents the v2 support as if it
  shipped. The installed wheel is the authority: `grep -c mini
  providers/opencode_cli.py` returns `0`. The docs were ahead of the release.
- `~/.opencode/bin/opencode2` is a shell wrapper that `exec`s `opencode`; it is
  the same v2 binary, not a v1 launcher.
- Permissions are written at `cao install` time. `cao launch --yolo` is a no-op
  for OpenCode; changing permissions requires reinstalling the profile.
- `allowedTools` vocabulary comes from `ROLE_TOOL_DEFAULTS`: `fs_*` is valid,
  the narrower `fs_write` is not recognized (and warns).
- MCP grants are per **server**, not per tool. `@cao-mcp-server` also authorizes
  `assign`, `handoff`, and the `workflow_*` tools. A Worker must not hold it.
- A project-local `opencode.json` can override CAO's managed tool wiring.
  Avoid conflicting project configuration.
- The first launch in a fresh CAO OpenCode config directory may install plugin
  dependencies and take several seconds.
- CAO's OpenCode config directory is hardcoded to `~/.aws/opencode` with no
  environment override. It does not follow `CAO_HOME_DIR`, and on this host it
  is a 9p Windows mount where POSIX modes are not stored.
- OpenCode has **no** filesystem sandbox comparable to Codex's
  `sandbox_mode`. A Worker with `execute_bash` runs with the operator's full
  filesystem and network access.

### Claude Code (not active)

- CAO enforces allowed/denied tools with native Claude Code flags, and it
  supports a `plan` permission mode.
- Claude Code remains an option for a future Planner if the Codex Planner proves
  unsuitable. No Claude profile exists, and the installed CLI is not part of the
  active architecture.

## 8. Doctor script

```bash
bash -n scripts/doctor.sh   # syntax check
bash scripts/doctor.sh      # read-only diagnostics
```

Exit status:

- `0`: no FAIL results, possibly WARN results.
- `1`: at least one FAIL result.

The doctor checks command presence, versions, the CAO version pin, CAO's
isolated interpreter, the active tmux path, and the TASK 03 additions:

- the active `CAO_HOME_DIR` matches the project pin;
- the CAO home is owned by the current user, is mode `0700`, and is not on a
  Windows filesystem;
- both repository profiles pass `cao profile validate`, with the custom
  `planner` role resolved against `cao config get agents.roles`; a custom role
  that is not actually defined is a FAIL, not an advisory warning;
- both profiles are present in the CAO agent store;
- both Codex layers exist, are mode `0600`, and contain
  `sandbox_mode = "read-only"` with `approval_policy = "never"`;
- neither profile's `allowedTools` contains `*`.

TASK 05 adds Reviewer schema, exact frontmatter policy, local-store equality,
and owner-only layer equality checks. The exact policy rejects wildcard
allowlists, missing named layers (which cause `--yolo`), incorrect model or
reasoning, and delegation grants. These are configuration checks, not a runtime
launch gate; invocation overrides and inherited MCP servers remain possible.

TASK 04 added Worker checks:

- `profiles/worker.md` passes `cao profile validate`;
- the Worker's `model` keeps the `-free` suffix **and** the `#max` variant —
  either losing `-free` (paid fallback) or losing `#max` (silent variant drop) is
  a FAIL;
- the Worker's `allowedTools` contains no `*` and no `@cao-mcp-server` (which
  would also grant `assign`/`handoff`/`workflow_*`);
- the intentional non-install is a WARN, not a silent PASS;
- `opencode --version` is reported, with a WARN for major version 2 because
  CAO 2.5.3 cannot launch it;
- the filesystem under `~/.aws` is reported, with a WARN when it is a 9p/drvfs
  mount where owner-only modes are impossible.

Each of the three new FAIL conditions was negative-tested by temporarily editing
`profiles/worker.md` and confirming exit status `1`, then restoring the file.

It reports the shadowed Ubuntu tmux without treating it as the active binary. It
does not read auth state, environment variable values, or credential files, and
it does not install or modify anything. It does not start the CAO server or
launch an agent.

The expected WARNs are the system Python 3.10.12 (deliberately unchanged), the
Worker's intentional non-install, the OpenCode v2 generation mismatch, and the
9p filesystem under `~/.aws`. A missing `cao` or `cao-server`, a tmux below 3.3, a
misconfigured CAO home, a missing or weakened Codex layer, a wildcard allowlist,
a Worker model that lost its free tier or `max` variant, a Worker granted CAO
orchestration tools, or an incompatible CAO runtime is a FAIL.

The doctor validates configuration, not behavior. It cannot prove the sandbox is
in force at runtime; use `codex --profile <name> sandbox -- <cmd>` for that. See
section 7.

## 9. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Doctor reports tmux FAIL | A different tmux is first on `PATH` | Run `command -v tmux` and `type -a tmux`; ensure `~/.local/bin` precedes `/usr/bin`. |
| `tmux` reports 3.2a in a fresh shell | `~/.local/bin` not on that shell's `PATH` | Check the shell profile; do not silently edit startup files. |
| `cao` not found after install | uv tool bin directory not on `PATH` | Check `uv tool dir --bin` and the shell path. |
| `cao --version` is not 2.5.3 | An upgrade or another installation won | Reinstall the pinned command; do not use `cao update`. |
| CAO commands use the wrong data directory | `CAO_HOME_DIR` is not exported in that shell | Wrap the command with `scripts/cao-env.sh`, or source it from Bash or zsh. Check `bash scripts/doctor.sh` for the pin. |
| Doctor reports `cao home mode` FAIL | The runtime directory was recreated with a permissive umask, or is on 9p | Run `bash scripts/cao-env.sh home`, then `chmod 700` the directory. Never locate it under `/mnt/c`. |
| `cao profile validate` warns about `planner` | `planner` is a project-defined role | Expected; it is resolved by `cao config set agents.roles.planner`. A missing role definition is a real error. |
| Codex refuses `--profile` | A legacy `[profiles.<name>]` table is present in `~/.codex/config.toml` | Remove the legacy table; this project uses `$CODEX_HOME/<name>.config.toml` layers instead. |
| Codex agent can write files | `allowedTools` contains `*`, so CAO used `--yolo` and dropped the profile | Remove the wildcard and reinstall the profile; re-run the sandbox probe. |
| Codex cannot delegate | The MCP server is missing from the profile, or the sandbox was widened | Do not relax the sandbox. Check `mcpServers` and the `-c mcp_servers.*` overrides in the built command. |
| Server exits immediately | Port conflict, CAO home issue, or missing tmux | Read the traceback and the server log under the pinned CAO home, or `~/.local/state/cao-server.log`. |
| CAO server port already in use | Another `cao-server` is running | Find it with `ss -ltnp`; stop it cleanly. Only one server should own a CAO home. |
| `/health` works but `/` returns 404 | Packaged Web UI assets missing | Reinstall the pinned wheel and verify `web_ui/index.html` exists. |
| Windows browser cannot reach localhost:9889 | WSL2 forwarding or server binding issue | Verify the listener is `127.0.0.1:9889`; test with Windows `curl.exe` before changing networking. |
| OpenCode worker stays blank on first launch | Plugin dependencies are installing | Wait up to the provider initialization timeout; check the pane. |
| `Unrecognized flag: --agent` / `--model` | CAO 2.5.3 launches v1 flags against an OpenCode v2 CLI | Do not add flags to work around it. The Worker is blocked; see [model-routing.md §5.2](model-routing.md#52-cao-253-cannot-launch-opencode-v2). |
| `cao install --provider opencode_cli` writes to `~/.aws/opencode` | CAO 2.5.3 hardcodes the path; no override exists | Do not install until the isolation blocker is resolved. See [model-routing.md §5.1](model-routing.md#51-opencode-configuration-cannot-be-relocated-off-the-9p-mount). |
| OpenCode free model returns 429 | Free-tier usage limit reached | Report it and stop the task; preserve state. Do not switch to a paid model or another account without operator approval. |
| Agent cannot see a file outside its worktree | Worktree path differs from main checkout | Provide the worker's own worktree path, not the operator's path. |

## 10. Known limitations

- CAO is pinned to **2.5.3**. The newer 2.5.4 release was available on the
  installation date but was not adopted.
- tmux **3.7c** was selected as the reviewed release for this task. tmux 3.8 was
  available on the installation date but was not evaluated.
- The tmux binary is built against Ubuntu 22.04 runtime libraries. It is not a
  portable static binary; rebuilding or upgrading the host may require a
  rebuild.
- The Web UI was verified with HTTP requests and Windows `curl.exe`, not by
  opening a graphical browser.
- The active tmux is selected by `PATH`. Non-interactive contexts with a
  restricted `PATH` may still resolve `/usr/bin/tmux` 3.2a; the doctor detects
  this.
- `~/.aws/opencode` resolves to the Windows filesystem, is not owner-only, and
  is CAO's hardcoded OpenCode config root with no override. `CAO_HOME_DIR` does
  not redirect provider-specific directories. Treat that path as world-readable
  and do not store secrets there. This is why the Worker is not installed.
- CAO 2.5.3 cannot launch OpenCode v2, and OpenCode 2.3.0 is v2. Until CAO is
  upgraded past 2.5.4 or an OpenCode v1 CLI is supplied, no OpenCode agent can
  run. See [model-routing.md §5](model-routing.md#5-blockers-why-the-worker-is-configured-but-not-installed).
- The Worker has **no OS-level sandbox**. `execute_bash` grants the operator's
  full filesystem and network access. A Git worktree bounds write conflicts, not
  access. See
  [architecture.md §8.1](architecture.md#81-the-four-enforcement-layers-are-not-interchangeable).
- OpenCode reads credentials from `~/.local/share/opencode/auth.json`, not from
  CAO's config directory. Relocating `OPENCODE_CONFIG_DIR` alone would not
  isolate credentials.
- `scripts/cao-env.sh` resolves its own location with `${BASH_SOURCE[0]:-$0}`,
  so it can be sourced from Bash or zsh and also works as an executable
  wrapper. The `exec` path does not return to the caller's shell.
- The CAO home contains local state created before this task's final
  configuration; nothing was migrated from the old `~/.aws` home, so any prior
  session history there is inaccessible to the pinned configuration.
- All three Codex profiles are validated and their launch commands were inspected,
  but **no agent has executed a real turn**. Terminal readiness detection,
  model behavior, and reasoning-effort support are unverified. See
  [model-routing.md](model-routing.md).
- The Worker profile exists and validates, but is not installed. Reviewer
  runtime independence and inherited MCP isolation remain unverified.

## 11. Security notes

- Keep `cao-server` bound to localhost. Default installations have
  authentication disabled.
- Do not run untrusted agents with production cloud credentials.
- Do not treat a Git worktree as a sandbox.
- Rotate a credential first if it is exposed; history rewriting is not a
  substitute for rotation.
- Review provider logs before sharing them; terminal output may contain
  sensitive repository content or tokens.
- The CAO home is outside the repository and must not be committed. It is
  owner-only on ext4; keep it that way.
- Do not add `"*"` to any profile's `allowedTools`; it silently disables the
  Codex sandbox.
- Do not add `@cao-mcp-server` to a Worker profile. CAO grants MCP tools per
  server, so it also authorizes `assign`, `handoff`, and the `workflow_*`
  dispatch tools — enough for a Worker to bypass the Supervisor's approval gate.
- Do not treat agent instructions or a Git worktree as a filesystem boundary.
  OpenCode has no sandbox; a Worker with `execute_bash` runs with the operator's
  full access.
- Do not install the Worker profile while `OPENCODE_CONFIG_DIR` is hardcoded to
  a 9p mount. Doing so would place runtime state where no owner-only mode can be
  enforced.
- Never configure a fallback model for the Worker. A 429 or unavailable model
  must stop the task, not degrade to a paid model.
- OpenCode credentials live in `~/.local/share/opencode/auth.json`, not in
  CAO's config directory. Do not copy, print, or relocate that file.
