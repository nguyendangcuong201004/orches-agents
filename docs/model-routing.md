# Model Routing and Verification Record

This document records which provider and model each agent role uses, how that was
verified, and what remains unverified. It deliberately separates four different
claims, because conflating them is how a configuration file gets mistaken for a
tested system:

| Claim | Meaning in this document |
| --- | --- |
| **Configured** | A value written in a profile or provider configuration file in this repository or installed on this host. |
| **Available** | The provider CLI lists the model identifier for this account. Listing is not a successful request. |
| **Runtime-tested** | A command was executed and its behavior observed without a model request (sandbox probes, prompt assembly, launch-command inspection). |
| **Model-tested** | An actual inference request completed and returned output. |

One inference request was attempted during TASK 03: a single probe against the
free OpenCode tier, which returned HTTP 429 and produced no output (see
§3.2). No further inference was attempted in TASK 04. No paid request was made,
and no Codex model request was made at all. TASK 05 also made no inference
request. Nothing in TASK 03, TASK 04, or TASK 05 is
**model-tested**.

## 1. Active routing

The offline [controller policy](controller-architecture.md) independently pins
these same model choices and rejects overrides, including paid fallback. This is
dry-run admission, not runtime enforcement. Its proposed Supervisor profile has
no direct CAO MCP grant and is not the installed profile in this table.
TASK 07A.3's offline candidate preflight compares the parsed profiles and
candidate command builders against these pins; generation detection uses
synthetic fixtures and is not a live provider or model test.

| Role | Provider | Model | Reasoning effort | Enforcement |
| --- | --- | --- | --- | --- |
| Supervisor | Codex CLI | `gpt-6.1-terra` | `medium` | `codexProfile: orches_supervisor` (read-only sandbox, `approval_policy = "never"`) |
| Planner | Codex CLI | `gpt-6.1-terra` | `xhigh` | `codexProfile: orches_planner` (same floor, no MCP servers) |
| Reviewer | Codex CLI | `gpt-6.1-terra` | `xhigh` | `codexProfile: orches_reviewer`; explicit read-only allowlist; inherited MCP caveat below |
| Worker | OpenCode CLI | `opencode/deepseek-v4.1-flash-free` | `max` variant | OpenCode `permission:` frontmatter (no wildcard, no MCP orchestration tools). Not installed; see §5. |

Source of truth:

- `profiles/supervisor.md` — `provider`, `model`, `codexProfile`, `codexConfig.model_reasoning_effort`.
- `profiles/planner.md` — the same fields with a higher reasoning effort.
- `profiles/reviewer.md` — explicit model, effort, security layer and tool ceiling.
- `profiles/worker.md` — `provider`, `model` (with the `#max` variant), `allowedTools`.
- `profiles/codex/orches_supervisor.config.toml` and
  `profiles/codex/orches_planner.config.toml` and
  `profiles/codex/orches_reviewer.config.toml` — the security floor, installed to
  `$CODEX_HOME` by `bash scripts/cao-env.sh codex-install`.

Planner reasoning effort is higher than the Supervisor's on purpose: planning
inspects more context and makes fewer, more consequential decisions, while the
Supervisor's loop is latency-sensitive orchestration.

## 2. Worker (configured, not installed)

| Role | Provider | Model | Variant | Status |
| --- | --- | --- | --- | --- |
| Worker | OpenCode CLI (`opencode_cli`) | `opencode/deepseek-v4.1-flash-free` | `max` | **Configured, not installed.** Blocked; see §5. |

Source of truth: `profiles/worker.md`. The model is written as one string,
`opencode/deepseek-v4.1-flash-free#max`, because that is the form CAO passes to
`--model`. OpenCode's own `--model` help documents the syntax as
`provider/model#variant`; `#max` is the reasoning-variant selector, not part of
the model ID.

The Worker deliberately uses the **free** tier. `opencode/deepseek-v4.1-flash`
(no `-free`) is a different, paid model. `scripts/doctor.sh` fails if the Worker
profile loses the `-free` suffix or the `#max` pin, so a silent move to a paid
model or a dropped variant cannot pass review.

## 2a. Reviewer (installed, no inference)

The Reviewer has separate instructions, `orches_reviewer`, explicit `fs_read`
and `fs_list`, and no declared MCP server. CAO validation and local store
discovery passed. CAO's command builder preserved `--profile orches_reviewer`,
`--model gpt-6.1-terra` and `model_reasoning_effort="xhigh"`, with no bypass
flag or MCP overrides. CAO permits a caller to override the model per launch;
the pin is the default, not a hard runtime ceiling.

The installed layer matches its repository copy with mode `0600`. A command run
with `codex --profile orches_reviewer sandbox` read `README.md`, failed to write
a disposable repository file with `EROFS`, and failed to create a network socket
with `EPERM`. A listener was reachable from the host as a positive control.
An explicit `workspace-write` override allowed a disposable repository write,
confirming that the normal read-only profile layer controls the shell probe.
`approval_policy = "never"` and `web_search = "disabled"` are configured but
their model-turn behavior was not tested. No agent session or inference ran.

**Important MCP limitation:** the command injects no MCP overrides, but Codex
merges inherited base configuration and CAO can inject plugin MCP servers.
An isolated synthetic test confirmed `mcp_servers = {}` does not erase a
base-config server. MCP processes can run outside the shell sandbox; neither
total delegation denial nor total automatic-network denial is established for
an actual session. Before authorizing a Reviewer session, independently audit
effective inherited MCP/plugin configuration without exposing credentials.
The doctor checks repository policy, not runtime launch overrides or inherited
configuration. See [review-contract.md](review-contract.md).

TASK 06 tested MCP inheritance with a synthetic configuration and selected a
candidate CAO commit for isolated evaluation. Actual effective Reviewer tools
remain unknown, so live Reviewer use is blocked. See
[compatibility-remediation-plan.md](compatibility-remediation-plan.md).

## 3. Verification performed

All checks below ran on **2026-11-14** against the installed toolchain:

| Component | Version |
| --- | --- |
| Codex CLI | 0.167.0 |
| OpenCode CLI | 2.3.0 |
| CAO | 2.5.3 |

### 3.1 Supervisor and Planner

**Available.** `codex debug models` lists `gpt-6.1-terra` with
`visibility: list`, `supported_in_api: true`, and reasoning efforts
`low, medium, high, xhigh, max, ultra`. The configured efforts `medium` and
`xhigh` are both in that set.

**Runtime-tested.** The launch command CAO builds for each profile was
inspected by calling the installed provider's command builder directly, without
starting a session. Both produce:

```text
codex --profile orches_supervisor --no-alt-screen --disable shell_snapshot \
  --model gpt-6.1-terra -c 'model_reasoning_effort="medium"' \
  -c 'mcp_servers.cao-mcp-server...' -c check_for_update_on_startup=false
```

```text
codex --profile orches_planner --no-alt-screen --disable shell_snapshot \
  --model gpt-6.1-terra -c 'model_reasoning_effort="xhigh"' \
  -c check_for_update_on_startup=false
```

Observations that this confirms:

- no `--yolo` (the `--dangerously-bypass-approvals-and-sandbox` flag is absent);
- the named profile layer is selected, so the sandbox and approval policy apply;
- the Supervisor receives four `mcp_servers.cao-mcp-server.*` overrides and the
  Planner receives none, which matches the intended delegation ceiling.

**Security floor runtime-tested.** `codex --profile orches_supervisor sandbox --
<cmd>` runs a command with the profile's sandbox applied. Observed results:

| Probe | Result |
| --- | --- |
| Write to `/tmp` | `Read-only file system` |
| Write to the project directory | `Read-only file system` |
| Read `README.md` | succeeds |
| `curl https://example.com` | `Could not resolve host` |
| `curl http://127.0.0.1:9889/health` | `Couldn't connect to server` (no server running) |

The same holds for `orches_planner`. This confirms both the filesystem and the
network side of the read-only sandbox.

**Negative control.** Re-running the same probe with
`-c 'sandbox_mode="workspace-write"'` succeeded in writing to `/tmp`. The
read-only outcome therefore comes from the profile layer, not from a global
default that would apply anyway. That distinction matters: it shows the layer is
actually loaded and effective.

**`approval_policy` is configured but not behaviorally tested.** No
approval-triggering action was attempted, because that would require a model
turn. The setting is present in both layers and the doctor checks it, but its
runtime effect is unverified.

`codex --profile <name> sandbox` (with no command) panics with `No command
specified to execute`, so a command argument is required.

**Model-tested: no.** No prompt was sent to either model.

### 3.2 Worker model

**Available.** `opencode models` lists `opencode/deepseek-v4.1-flash-free`
among the OpenCode-hosted models (OpenCode 2.3.0; the catalog listed 488 IDs when
re-checked in TASK 04, versus 549 in TASK 03 — the catalog is remote and its size
drifts, which is itself a reason not to treat a count as a test). The
cached catalog (`~/.cache/opencode/models.json`) reports
`reasoning_options: [{"type": "effort", "values": ["low", "high", "max"]}]`, so
`max` is a value the model advertises.

**Runtime-tested, no inference (TASK 04).** CAO's launch builder passes
`--model 'opencode/deepseek-v4.1-flash-free#max'` through verbatim; the variant
survives. A live OpenCode TUI footer rendered
`deepseek-v4.1-flash-free [max]`, confirming the identifier and variant parse
and are applied. No prompt was sent.

**Model-tested: no, and the earlier probe failed for an external reason.** In
TASK 03 a single request returned HTTP **429** with `provider.free-limit`
(`FreeUsageLimitError: Free usage limit reached`), `retryAfterMs` roughly 19
hours. No further inference was attempted in TASK 04; the rate limit was not
bypassed.

Consequences, stated plainly:

- the identifier is real and the variant is preserved, but **Worker output is
  unverified**;
- the free model is rate-limited, so a Worker based on it is not reliable for a
  real task without operator intervention;
- switching to a paid model requires explicit operator approval and is **not** an
  acceptable silent fallback. A Worker profile must fail loudly rather than
  degrade to a billed model.

## 4. OpenCode integration (Worker)

### 4.1 How CAO launches OpenCode

CAO 2.5.3's `opencode_cli` provider builds this command
(`providers/opencode_cli.py::_build_launch_command`), with no inference request:

```text
OPENCODE_CONFIG=~/.aws/opencode/opencode.json \
OPENCODE_CONFIG_DIR=~/.aws/opencode \
OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MOUSE=1 \
OPENCODE_DISABLE_TERMINAL_TITLE=1 OPENCODE_CLIENT=cao TERM=xterm-256color \
opencode --agent worker --model 'opencode/deepseek-v4.1-flash-free#max'
```

**Runtime-tested, no inference.** Calling that builder with the Worker profile
produces exactly the string above. The model string — including `#max` — is
passed through verbatim; `shlex.join` quotes it, which the shell strips, so
`--model` receives `opencode/deepseek-v4.1-flash-free#max` as one argument. CAO
does not parse, rewrite, or drop the variant. `resolve_launch_model(None,
profile)` returns the profile's `model` field unchanged, so no fallback model is
configured anywhere in the chain.

The variant was also observed in a live TUI footer (`Mini` renders
`deepseek-v4.1-flash-free [max]`), which confirms the identifier parses and the
variant is applied client-side. That is a configuration observation, **not** an
inference result.

### 4.2 Permission translation

CAO translates `allowedTools` into OpenCode `permission:` frontmatter at install
time. The Worker's resolved list is `fs_*` and `execute_bash`, which becomes:

| OpenCode tool | Effect | Why |
| --- | --- | --- |
| `read`, `glob`, `grep` | allow | `fs_*` |
| `edit`, `write` | allow | `fs_*` |
| `bash` | allow | `execute_bash` |
| `todowrite`, `skill` | allow | hardcoded allow (in-memory / additive) |
| `task` | deny | subagents escape CAO terminal tracking |
| `webfetch`, `websearch`, `codesearch` | deny | network egress |
| `question` | deny | blocks unattended flows |

`allowedTools: ["*"]` would set all 13 to `allow`; the Worker must never use it,
and the doctor fails on a wildcard.

**`fs_write` is not in CAO's validator vocabulary.** CAO derives its valid tool
vocabulary from `ROLE_TOOL_DEFAULTS`, which contains `fs_*` but not `fs_write`.
Listing `fs_write` emits a validator warning while translating to the same
permission set as `fs_*`. The Worker therefore lists `fs_*`, `execute_bash`, and
nothing else.

### 4.3 The Worker gets no CAO orchestration tools

The Worker declares no `mcpServers` and does not list `@cao-mcp-server`.

This is deliberate and load-bearing. In CAO 2.5.3 the MCP grant is per **server**,
not per tool: `_tool_denied_reason` returns "allowed" as soon as the caller's
list contains `@cao-mcp-server`. That one entry would also authorize `assign`,
`handoff`, `assign_elastic`, `workflow_run`, `workflow_resume`, and
`workflow_start` — i.e. a Worker could mint new terminals under another profile
and bypass the Supervisor's approval gate. There is no way to grant
`send_message` alone.

Worker reporting therefore does **not** depend on MCP. A blocking `handoff`
captures the Worker's final response from the terminal, and `assign` can be
followed by `cao agent result`. A Worker that needs to push a callback needs the
orchestration grant, which is why `handoff` is the supported mode for now.

### 4.4 What is enforced, and what is not

These are four different controls and they are not interchangeable:

| Layer | Enforced by | Strength |
| --- | --- | --- |
| Agent instructions in `profiles/worker.md` | The model, by convention | Soft. A prompt cannot prevent an action. |
| OpenCode `permission:` frontmatter | OpenCode, at install time | Hard for the 13 built-in tools; binary allow/deny. |
| CAO delegation ceiling | CAO MCP server | Hard for `assign`/`handoff`; only when the grant is absent. |
| Git worktree isolation | Git | Bounds accidental overlap between Workers. Not a sandbox. |
| OS sandbox | No layer provides this for OpenCode | **Absent.** |

`bash: allow` is a broad capability. The Worker can run any command the
operator's user can run, reach the network, and read any file that user can
read — including files outside its worktree. OpenCode exposes no
`sandbox_mode`/`approval_policy` equivalent to Codex's, and CAO does not add one.
Neither the prompt nor a worktree prevents this. Treat a Worker as a
fully-trusted local process, not as a contained one.

## 5. Blockers: why the Worker is configured but not installed

Two independent blockers prevent a safe, functional Worker install. Both are
outside this repository's control; neither was worked around.

### 5.1 OpenCode configuration cannot be relocated off the 9p mount

**Requirement:** CAO-managed OpenCode state must be owner-only on ext4. The
preferred target was `~/.local/state/orches-agents/opencode`.

**Finding: not achievable with CAO 2.5.3 through any documented mechanism.**

- `OPENCODE_CONFIG_DIR`, `OPENCODE_AGENTS_DIR`, and `OPENCODE_CONFIG_FILE` are
  module constants in `constants.py`, computed as
  `Path.home() / ".aws" / "opencode"`. There is **no environment override**;
  the only `Path.home()`-relative provider directory with one is
  `CAO_AGENTS_DIR` for Kiro.
- CAO's own source comment confirms it: *"`OPENCODE_CONFIG_FILE` is fixed at
  `~/.aws/opencode/opencode.json` in production (there is no override for it)"*
  (`utils/opencode_config.py`).
- CAO does **not** inherit `OPENCODE_CONFIG_DIR` from the environment. Verified
  directly: exporting `OPENCODE_CONFIG_DIR=/tmp/...` and importing
  `cli_agent_orchestrator.constants` still reports `~/.aws/opencode`. CAO then
  *sets* both `OPENCODE_CONFIG` and `OPENCODE_CONFIG_DIR` in the launch command,
  overriding whatever the operator exported.
- `CAO_HOME_DIR` does not move it. The docs state the same, and two CAO homes
  would share one `opencode.json` and one `cao-grants.json`.
- `cao config` exposes no key for it. `agents.dirs` has entries for `kiro_cli`,
  `claude_code`, `codex`, and `cao_installed` only.
- Upstream `main` has the same hardcoded constant.

**Why that is a security problem here:** `~/.aws` is a symlink to
`/mnt/c/Users/Admin/.aws` on 9p. The mount has no `metadata` option, so Linux
permission bits are not stored: `~/.aws/credentials` and `~/.aws/config` report
mode `777` despite AWS writing them `600`. Any directory CAO creates under
`~/.aws/opencode` therefore cannot be owner-only, which is exactly what TASK 03
moved the CAO home to avoid.

**Separate, additive finding:** OpenCode reads credentials from its **data**
directory (`~/.local/share/opencode/auth.json`, mode `0600`), not from
`OPENCODE_CONFIG_DIR`. Relocating `OPENCODE_CONFIG_DIR` alone would not isolate
credentials anyway — `XDG_DATA_HOME` would also have to move. With
`OPENCODE_CONFIG_DIR` moved and `XDG_DATA_HOME` unchanged, `opencode auth list`
still listed every stored credential.

**Not done, deliberately:** creating a symlink under `~/.aws` (requires explicit
operator approval), patching CAO, monkey-patching the provider, or exporting
`HOME` for the whole server (which would also relocate `~/.codex`, breaking the
Codex profiles).

### 5.2 CAO 2.5.3 cannot launch OpenCode v2

The installed OpenCode CLI is **2.3.0**, a v2 release whose root command accepts
neither `--agent` nor `--model`:

```text
$ opencode --agent worker
ERROR: Unrecognized flag: --agent in command opencode
$ opencode --model foo/bar
ERROR: Unrecognized flag: --model in command opencode
```

The exact command CAO builds (from §4.1) fails the same way under a real TTY:

```text
Unrecognized flag: --agent in command opencode
Unrecognized flag: --model in command opencode
```

v2 requires `opencode mini --standalone --agent <id> --model <m>`. CAO 2.5.3's
provider hardcodes `["opencode"]` plus `--agent`/`--model` and contains no
`mini` or `--standalone` handling at all (zero occurrences in
`providers/opencode_cli.py`). The status detector also expects v1's
`ctrl+p commands` footer; v2 renders `ctrl+p menu`, so `IDLE`/`COMPLETED`
detection would fail even if the launch succeeded.

This contradicts CAO's published `docs/opencode-cli.md`, which documents a
`CLI generations` table with v2 support. That support exists on upstream `main`
(`cmd_parts += ["mini", "--standalone"]`) but **not** in the published 2.5.3
wheel, and not in 2.5.4 either — the 2.5.4 sdist has zero `mini` occurrences.
The documentation is ahead of the release.

`~/.opencode/bin/opencode2` is a two-line shell wrapper that `exec`s `opencode`;
it is the same v2 binary, not a v1 launcher.

### 5.3 Consequence

The Worker profile is written, validated, and reviewed, but **not installed**.
Installing it would write state to a directory that cannot be owner-only, and the
resulting agent could not be launched anyway. `scripts/doctor.sh` reports both
blockers as WARN and reports the intentional non-install as WARN, so the state
is visible rather than silently "green".

**Resolution requires an operator decision.** TASK 06 selected upstream commit
`f31e6163042f23407c129ddeb9657168878fe31d` for future isolated evaluation.
It adds v2 support but still hardcodes the OpenCode configuration root; an
upgrade alone fixes neither runtime isolation nor Reviewer MCP inheritance.
Alternatives and fail-closed migration gates are documented in
[compatibility-remediation-plan.md](compatibility-remediation-plan.md). No model
or provider change is authorized.

## 6. Rules that keep routing honest

1. **Configuration, not instructions.** Provider, model, reasoning effort,
   sandbox, and approval policy live in profile frontmatter and Codex layers.
   Agent Markdown instructions must not name a model. Rewriting a model must not
   require editing prose.
2. **No silent fallback.** A missing profile, missing layer, or unavailable
   model stops the run. Neither the Supervisor nor a Worker may substitute a
   different model, especially a paid one.
3. **Listing is not availability.** `debug models` and `opencode models` read a
   catalog. Only a completed request proves the model works for this account.
4. **A sandbox is the only hard control for Codex.** Codex tool allowlists are
   prompt-based; `sandbox_mode` and `approval_policy` are enforced by the CLI.
   Any change that launches Codex with `--yolo` silently discards them, and CAO
   does exactly that when `allowedTools` contains `"*"`.
5. **Reasoning effort is a cost lever.** Raising `model_reasoning_effort`
   increases token usage. Changing it is a routing decision, not a bug fix.

## 7. How to change or re-verify routing

Change the model in one place per role:

```bash
# Edit provider/model/effort in the profile frontmatter, then reinstall.
"${EDITOR:-vi}" profiles/supervisor.md
bash scripts/cao-env.sh cao install ./profiles/supervisor.md

# Re-validate and inspect the resulting launch command.
bash scripts/cao-env.sh cao profile validate profiles/supervisor.md
bash scripts/doctor.sh
```

For the Worker, edit `model:` in `profiles/worker.md` — never the Markdown body.
The value must keep the `-free` suffix and the `#max` variant, or
`scripts/doctor.sh` fails. Reinstall is the same command with `worker.md`:

```bash
bash scripts/cao-env.sh cao install --provider opencode_cli ./profiles/worker.md
```

Do not run that install until §5 is resolved. Installing writes to
`~/.aws/opencode`, which cannot be owner-only on this host.

Re-verify availability before trusting a new identifier:

```bash
codex debug models | grep -i '<model-slug>'
opencode models | grep -i '<provider>/<model>'
```

`codex debug models` is a diagnostic command that prints the model catalog; it
does not start an agent or send a prompt. `opencode models` prints the local
catalog and talks to the OpenCode background service, which it may start.

Do not re-verify by sending a prompt to a paid model without operator approval.

## 8. Known gaps

- No agent has executed a real turn. Terminal-state detection, tmux readiness
  markers, and provider-specific idle detection are therefore untested for these
  profiles.
- The Worker cannot be installed or launched at all: see §5.1 (config location)
  and §5.2 (v2 launch path). Both are upstream limitations, not configuration
  errors in this repository.
- The Worker model cannot be exercised at all while the free-tier limit is
  exhausted.
- Codex reasoning-effort support is confirmed only from the catalog, not from an
  observed request. A model that ignores `model_reasoning_effort` would still
  accept the launch command.
- CAO resolves `codexProfile` to `$CODEX_HOME/<name>.config.toml` for Codex
  0.167.0. A future Codex release that changes profile resolution would break
  the security floor; the doctor checks the files, not the resolver, so re-run
  the sandbox probe after any Codex upgrade.
- Whether OpenCode's `#max` variant produces materially different output is
  unverified. Only that the selector is accepted and applied is verified.
- The Worker has no OS-level sandbox. `bash: allow` means it can read files
  outside its worktree and reach the network with the operator's privileges.
