# TASK 07A — Isolated CAO candidate evaluation

**Result: investigate further; do not promote.** The candidate builds the
required OpenCode v2 command and passes targeted offline tests, but its
Supervisor delegation default is unrestricted and synthetic plugin delivery can
place an MCP server in the Reviewer's Codex launch command. Actual Reviewer
isolation, live v2 operation and safe parallel Workers remain unverified. The
Worker remains uninstalled; Reviewer live execution remains blocked.

**Incident:** a local `git show --show-signature` was inadvertently run outside
the sanitized evaluation environment. GnuPG reported creating `~/.gnupg` and
`~/.gnupg/pubring.kbx`; the public signing key was missing and local signature
verification failed. These newly created files were left untouched. No
credential content was read or copied. This was an unintended write outside the
authorized evaluation directory and should be reviewed by the operator.

## Provenance and isolated installation

- Official origin: `https://github.com/awslabs/cli-agent-orchestrator.git`.
  Detached HEAD is exactly `f31e6163042f23407c129ddeb9657168878fe31d`;
  source checkout was clean after the evaluation. GitHub's API reports the
  commit signature verified; **local cryptographic verification was not
  achieved** because the public key is unavailable.
- PR #1173 changes the OpenCode provider, generation probe, provider manager,
  docs, unit fixtures and a live delegation test. The latter was not run.
- Evaluation root: `~/.local/state/orches-agents/candidate-07a` on ext4, mode
  `0700`. It contains `source/`, `venv/`, `home/`, `xdg-config/`, `xdg-data/`,
  `xdg-cache/`, `cao/`, `codex/`, `tmp/` and `reports/`. These artifacts are
  outside Git and retained for inspection. They are not a security sandbox.
- Python 3.13.0 and uv 0.13.8 were used. The checked-in lock has 136 package
  entries: 135 registry packages and the editable project; artifact URLs point
  to `files.pythonhosted.org` and each has a lock hash. A frozen, wheel-only
  sync installed 115 dependencies, without building dependency sdists. The
  reviewed project build hook can invoke Cargo; `CAO_TUI_AUTOBUILD=0` disabled
  that path. The separately pinned wheel-only build backend `hatchling==1.31.0`
  added `trove-classifiers==2026.9.21.13`; the project was then installed with
  no dependency resolution and no build isolation. The evaluation wheel is pure
  Python and does not establish `cao tui` availability.
- The resulting environment contains 118 distributions. `uv pip check` passed.
  The exact resolved list is `reports/resolved-requirements.txt`; the sanitized
  source and artifact manifest is `reports/manifest.json`. The `uv.lock`
  SHA-256 is `2c2c9d1cbb9ea69ff63d270dfa43ff41d50ce3fffb355ce65e9086508ee5accd`;
  the locally built wheel SHA-256 is
  `4691c0fc7c1351195b03a8b0fe20eb27c378272846e30a06db66a7707538a4be`.
  The backend was pinned separately, not in the upstream lock; this is a
  reproducibility limitation. No independent vulnerability scan was run.
- Compared with the 2.5.3 tag, the candidate raises the Python minimum to 3.11,
  widens `fastmcp` and `libtmux` bounds and adds a direct `dnspython` floor.
  Candidate metadata still says **2.5.4**; do not identify this commit by
  version number alone.

## OpenCode v2 and isolated paths

The candidate's real `detect_opencode_major()` ran only the installed
`opencode --version` and `opencode mini --help` under the synthetic environment
and selected major **2**. An in-process command-builder check produced these
exact executable arguments, without executing them:

```text
opencode mini --standalone --agent worker --model opencode/deepseek-v4.1-flash-free#max
```

The free identifier and `#max` are one preserved argument; no fallback was
configured in the examined path. Upstream tests cover missing flags and unknown
generations failing closed. This does not prove inference availability, startup
readiness or model behavior on OpenCode 2.3.0.

With a clean `env -i` and dedicated HOME, XDG paths, `CODEX_HOME` and
`CAO_HOME_DIR`, candidate constants resolved the managed OpenCode config to
`candidate-07a/home/.aws/opencode`, not the real `~/.aws`. A fresh private tmux
server on a unique evaluation socket ran a synthetic subprocess that inherited
all six designated HOME/XDG/CAO/Codex paths; only that test server was stopped.
This proves that particular clean-server case, **not** inheritance through an
existing tmux server, login shell, real CAO agent, provider subprocess or
parallel deployment. No personal auth or provider config was supplied. The
candidate still hardcodes its OpenCode root relative to HOME; setting
`CAO_HOME_DIR` alone does not move it. The evaluation directory and venv are
not filesystem or network containment.

## Profile and permission regression findings

Candidate `cao profile validate` returned exit 0 for all four repository
profiles. Planner produced the expected advisory: its custom role is not
built-in and needs the project role definition in the candidate CAO settings.
No profile was installed in either runtime. In-process parsing and command
construction confirmed:

| Profile | Candidate resolved allowlist | Candidate delegation ceiling | Model / effort |
| --- | --- | --- | --- |
| Supervisor | `@cao-mcp-server`, `fs_read`, `fs_list` | **`*` by default** | `gpt-6.1-terra` / `medium` |
| Planner | `fs_read`, `fs_list` | `fs_read`, `fs_list` | `gpt-6.1-terra` / `xhigh` |
| Worker | `fs_*`, `execute_bash` | `fs_*`, `execute_bash` | `opencode/deepseek-v4.1-flash-free#max` |
| Reviewer | `fs_read`, `fs_list` | `fs_read`, `fs_list` | `gpt-6.1-terra` / `xhigh` |

The candidate now supports `delegateTools`; when omitted its `supervisor` role
defaults to unrestricted delegation. This is not an unrestricted Supervisor
shell, but it violates the intended bounded delegation policy. Before any
migration, evaluate an explicit non-wildcard `delegateTools` declaration for
the Supervisor that includes the authorized Worker capabilities. Candidate
resolution also unions the parent's own tools into its ceiling, including its
CAO MCP grant; a bounded list alone does not prove every child is safe.
Enforce and verify child profile grants separately. Do not modify production
profiles without an authorized migration.

Supervisor, Planner and Reviewer command-builder probes selected their
respective named profiles and configured model/effort without a bypass flag.
Planner and Reviewer had no profile-declared MCP overrides in that baseline.
This was an in-memory profile-loading probe, not a running session or a
complete test of store precedence, real effective settings or OS enforcement.
Caller-supplied model and effort overrides were also observed to win in a
synthetic Reviewer build. Source inspection shows the launch CLI's explicit
`--allowed-tools` option also takes precedence over the profile's allowlist;
that override was not exercised by starting an agent. Callers need a
fail-closed routing and permission policy.

## Synthetic Reviewer MCP tests

Using only a dedicated, unauthenticated `CODEX_HOME` and fake server entries:

- Empty base config listed no servers.
- A base server remained enabled under `mcp_servers = {}`.
- A per-server `enabled = false` profile disabled the known server.
- Both a later CLI override and a trusted-project override re-enabled that
  synthetic server.
- An in-memory fake CAO plugin delivery was merged into a Reviewer profile and
  emitted as an MCP server override in its Codex launch command, even though
  its resolved CAO allowlist remained `fs_read`, `fs_list`. No synthetic
  server was started and tool reachability was not tested.

Separate named layers are not proof of separate `CODEX_HOME` values. CAO passes
environment through sessions and terminals, but reliable, restricted per-role
delivery of distinct homes has not been demonstrated. Future authenticated
Reviewer operation requires an operator-approved provisioning mechanism that
does not copy existing credentials, plus a complete, fail-closed audit of
trusted-project, managed, plugin, app, hook and caller overrides. The user's
actual Codex MCP configuration and authentication were not inspected.

## Tests and limitations

All tests below used the disposable environment, synthetic CAO home, restricted
PATH and no provider session:

| Check | Result |
| --- | --- |
| Upstream `test/providers/test_opencode_cli_v2.py` | 88 passed, 2 Pydantic deprecation warnings; exit 0 |
| Upstream `test/providers/test_opencode_cli_unit.py` | 64 passed, 2 Pydantic deprecation warnings; exit 0 |
| Upstream `test/utils/test_delegation.py` | 66 passed; exit 0 |
| Four profile schema validations | Exit 0; Planner custom-role advisory |
| Free-model v2 argv, named-profile builders, synthetic MCP precedence and private tmux inheritance | Passed |
| `uv pip check` | 118 packages compatible; exit 0 |

The live upstream delegation test, broad integration/e2e suites, authentication,
model inference, actual MCP tool calls, real terminal readiness/completion,
parallel Workers and full worktree cleanup regressions were **not run**. The
candidate server was not started. Tests use fixtures and mocks; they are not
proof of production operation. Active CAO remains 2.5.3 and production profile
copies match the installed ones; no active database or authentication state was
read to establish byte-for-byte identity.

## Required decisions and next action

Do not promote until the Supervisor delegation ceiling, plugin injection,
effective Reviewer MCP isolation, profile overrides, distinct Codex homes,
authentication provisioning and real runtime isolation have been resolved and
independently tested. Review candidate dependency provenance/security and
complete the broader migration diff. Only then may the operator separately
approve a controlled migration and any live provider or model use.

**Recommended next task:** TASK 07B — Controlled Migration, only after those
security blockers are addressed and the operator approves the migration scope.
