# Setup and Environment Baseline

This document records the environment audited in Phase 01, the components
installed in TASK 02, and the procedure to reproduce, verify, and roll back
that installation.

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
| OpenCode CLI | 2.3.0 | PASS | Worker provider. CAO marks OpenCode support experimental. |
| Codex CLI | 0.167.0 | PASS | Reviewer provider. |
| Claude Code CLI | 2.1.126 | PASS | Planner provider. |
| GitHub CLI | 2.104.0 | PASS | Optional; needed for later PR work. |
| AWS CLI | 2.32.7 | PASS | Optional; CAO is local-first and does not require it. |
| CAO | 2.5.3 | PASS | Pinned uv tool installation. |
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

## 2. TASK 02 installation record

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

## 3. Start, stop, and access

### Foreground

```bash
cao-server --host 127.0.0.1 --port 9889
```

Stop with `Ctrl-C` in the same terminal. Do not kill unrelated processes.

### Background

```bash
nohup cao-server --host 127.0.0.1 --port 9889 \
  > "$HOME/.local/state/cao-server.log" 2>&1 &
echo $! > "$HOME/.local/state/cao-server.pid"

# Later:
kill -TERM "$(cat "$HOME/.local/state/cao-server.pid")"
```

Create `~/.local/state` first if it does not exist. Keep server logs outside the
repository.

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
6. Start the server with explicit localhost binding, check `/health`, and
   confirm the dashboard assets load.
7. Run `bash scripts/doctor.sh`; resolve any FAIL and explain every WARN.

## 5. Uninstall and rollback

These steps remove only components installed in TASK 02. They do not touch
provider CLIs, provider authentication, `/usr/bin/tmux`, or user tmux sessions.

```bash
# Remove CAO and its isolated environment (also removes its four entry points).
uv tool uninstall cli-agent-orchestrator

# Remove the user-local tmux build and its PATH entry.
rm "$HOME/.local/bin/tmux"
rm -rf "$HOME/.local/opt/tmux-3.7c"
```

After removing the symlink, `tmux` resolves to the preserved Ubuntu 3.2a. CAO
will then fail its tmux requirement, so remove CAO first or keep tmux until CAO
is no longer needed.

CAO's data directory (`~/.aws/cli-agent-orchestrator`) is not removed by the
uninstall. It contains local state and logs. Inspect it and obtain operator
approval before deleting it.

No `.zshrc` or other shell startup change was made, so there is no PATH change
to revert.

## 6. CAO data and configuration locations

| Path | Purpose |
| --- | --- |
| `~/.aws/cli-agent-orchestrator/` | CAO home: database, FIFOs, logs, skills. |
| `~/.aws/cli-agent-orchestrator/db/` | Local session/terminal state. |
| `~/.aws/cli-agent-orchestrator/logs/` | Server logs and terminal snapshots. |
| `~/.aws/cli-agent-orchestrator/logs/terminal/` | Terminal snapshots and scrollback on teardown. |
| `~/.aws/cli-agent-orchestrator/skills/` | Installed skills. |
| `~/.aws/opencode/` | CAO-managed OpenCode configuration, when OpenCode is used. |

`CAO_HOME_DIR` can relocate CAO's data tree, but some provider directories such
as `~/.aws/opencode` do not follow it. All CAO processes must resolve the same
home.

**Permission limitation on this host:** `~/.aws` is a symlink to
`/mnt/c/Users/Admin/.aws`, so CAO's data lives on the Windows 9p filesystem.
CAO requests `0700` for its home, but the observed mode is `0777` because of
that filesystem. Treat the CAO home as readable by other local users and do not
store secrets there. A future hardening step can set `CAO_HOME_DIR` to a
directory on the Linux ext4 filesystem, verify `0700`, and update the provider
configuration accordingly; that change was not made in TASK 02.

Terminal logs can contain sensitive repository output. Treat them as
confidential and redact before sharing.

## 7. Provider-specific notes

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

## 8. Doctor script

```bash
bash -n scripts/doctor.sh   # syntax check
bash scripts/doctor.sh      # read-only diagnostics
```

Exit status:

- `0`: no FAIL results, possibly WARN results.
- `1`: at least one FAIL result.

The doctor checks command presence, versions, the CAO version pin, CAO's
isolated interpreter, and the active tmux path. It reports the shadowed Ubuntu
tmux without treating it as the active binary. It does not read auth state,
environment variable values, or credential files, and it does not install or
modify anything. It does not start the CAO server.

The expected WARN is the system Python 3.10.12, which is deliberately unchanged.
A missing `cao` or `cao-server`, a tmux below 3.3, or an incompatible CAO
runtime is a FAIL.

## 9. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Doctor reports tmux FAIL | A different tmux is first on `PATH` | Run `command -v tmux` and `type -a tmux`; ensure `~/.local/bin` precedes `/usr/bin`. |
| `tmux` reports 3.2a in a fresh shell | `~/.local/bin` not on that shell's `PATH` | Check the shell profile; do not silently edit startup files. |
| `cao` not found after install | uv tool bin directory not on `PATH` | Check `uv tool dir --bin` and the shell path. |
| `cao --version` is not 2.5.3 | An upgrade or another installation won | Reinstall the pinned command; do not use `cao update`. |
| Server exits immediately | Port conflict, CAO home issue, or missing tmux | Read the traceback and `~/.aws/cli-agent-orchestrator/logs/`. |
| CAO server port already in use | Another `cao-server` is running | Find it with `ss -ltnp`; stop it cleanly. Only one server should own a CAO home. |
| `/health` works but `/` returns 404 | Packaged Web UI assets missing | Reinstall the pinned wheel and verify `web_ui/index.html` exists. |
| Windows browser cannot reach localhost:9889 | WSL2 forwarding or server binding issue | Verify the listener is `127.0.0.1:9889`; test with Windows `curl.exe` before changing networking. |
| CAO folders are mode 0777 | `~/.aws` is on the Windows 9p filesystem | Do not store secrets there; plan a `CAO_HOME_DIR` migration to ext4. |
| OpenCode worker stays blank on first launch | Plugin dependencies are installing | Wait up to the provider initialization timeout; check the pane. |
| Codex worker asks for approval | Interactive approval policy | Use a non-interactive `codexProfile`; CAO cannot answer approval prompts. |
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
- CAO's data directory currently sits on the Windows filesystem through the
  existing `~/.aws` symlink and has broad filesystem permissions.
- No agent profile, authentication flow, provider session, or workflow has been
  configured or executed.

## 11. Security notes

- Keep `cao-server` bound to localhost. Default installations have
  authentication disabled.
- Do not run untrusted agents with production cloud credentials.
- Do not treat a Git worktree as a sandbox.
- Rotate a credential first if it is exposed; history rewriting is not a
  substitute for rotation.
- Review provider logs before sharing them; terminal output may contain
  sensitive repository content or tokens.
- The CAO home is outside the repository and must not be committed.
