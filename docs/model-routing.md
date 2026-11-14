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
§3.2). No paid request was made, and no Codex model request was made at all.
Nothing in TASK 03 is **model-tested**.

## 1. Active routing

| Role | Provider | Model | Reasoning effort | Enforcement |
| --- | --- | --- | --- | --- |
| Supervisor | Codex CLI | `gpt-6.1-terra` | `medium` | `codexProfile: orches_supervisor` (read-only sandbox, `approval_policy = "never"`) |
| Planner | Codex CLI | `gpt-6.1-terra` | `xhigh` | `codexProfile: orches_planner` (same floor, no MCP servers) |

Source of truth:

- `profiles/supervisor.md` — `provider`, `model`, `codexProfile`, `codexConfig.model_reasoning_effort`.
- `profiles/planner.md` — the same fields with a higher reasoning effort.
- `profiles/codex/orches_supervisor.config.toml` and
  `profiles/codex/orches_planner.config.toml` — the security floor, installed to
  `$CODEX_HOME` by `bash scripts/cao-env.sh codex-install`.

Planner reasoning effort is higher than the Supervisor's on purpose: planning
inspects more context and makes fewer, more consequential decisions, while the
Supervisor's loop is latency-sensitive orchestration.

## 2. Future roles (not configured)

| Role | Planned provider | Planned model | Status |
| --- | --- | --- | --- |
| Worker | OpenCode CLI | `opencode/deepseek-v4.1-flash-free#max` | **Not created.** Planned for TASK 04. |
| Reviewer | Codex CLI | `gpt-6.1-terra` (`xhigh`) | **Not created.** Planned for a later task. |

The Worker model is a plan, not a configured value. It is recorded here so the
next task can verify it instead of re-deriving it. The `#max` suffix is
OpenCode's reasoning-variant selector (`provider/model#variant`), not part of
the model ID.

The Reviewer is expected to reuse the Codex provider but needs its own named
`codexProfile`; it must not share the Supervisor's layer, because the Supervisor
profile grants CAO orchestration tools.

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

### 3.2 Worker model candidate

**Available.** `opencode models` lists `opencode/deepseek-v4.1-flash-free`
among the OpenCode-hosted models (OpenCode 2.3.0, 549 model IDs listed).

**Runtime-tested.** `opencode run --model "opencode/deepseek-v4.1-flash-free#max"`
accepts the identifier and starts a session, so the `provider/model#variant`
form parses.

**Model-tested: no, and it failed for an external reason.** The single probe
request returned HTTP **429** with `provider.free-limit`
(`FreeUsageLimitError: Free usage limit reached`). The free tier is exhausted
for this account, with `retryAfterMs` of roughly 19 hours at the time of the
probe.

Consequences for TASK 04, stated plainly:

- the identifier is real, but **Worker output is unverified**;
- the free model is rate-limited, so a Worker based on it is not reliable for a
  real task without operator intervention;
- switching to a paid model requires explicit operator approval and is **not** an
  acceptable silent fallback. A Worker profile must fail loudly rather than
  degrade to a billed model.

## 4. Rules that keep routing honest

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

## 5. How to change or re-verify routing

Change the model in one place per role:

```bash
# Edit provider/model/effort in the profile frontmatter, then reinstall.
"${EDITOR:-vi}" profiles/supervisor.md
bash scripts/cao-env.sh cao install ./profiles/supervisor.md

# Re-validate and inspect the resulting launch command.
bash scripts/cao-env.sh cao profile validate profiles/supervisor.md
bash scripts/doctor.sh
```

Re-verify availability before trusting a new identifier:

```bash
codex debug models | grep -i '<model-slug>'
opencode models | grep -i '<provider>/<model>'
```

`codex debug models` is a diagnostic command that prints the model catalog; it
does not start an agent or send a prompt. `opencode models` prints the local
catalog and talks to the OpenCode background service, which it may start.

Do not re-verify by sending a prompt to a paid model without operator approval.

## 6. Known gaps

- No agent has executed a real turn. Terminal-state detection, tmux readiness
  markers, and provider-specific idle detection are therefore untested for these
  profiles.
- The Worker model cannot be exercised at all while the free-tier limit is
  exhausted.
- Codex reasoning-effort support is confirmed only from the catalog, not from an
  observed request. A model that ignores `model_reasoning_effort` would still
  accept the launch command.
- CAO resolves `codexProfile` to `$CODEX_HOME/<name>.config.toml` for Codex
  0.167.0. A future Codex release that changes profile resolution would break
  the security floor; the doctor checks the files, not the resolver, so re-run
  the sandbox probe after any Codex upgrade.
