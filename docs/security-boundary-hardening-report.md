# TASK 07A.1 — Candidate security boundary investigation

**Decision: no-go for TASK 07B and no candidate promotion.** A candidate-only
Supervisor ceiling rejects several excess grants in offline tests, but it also
permits delegation of the Supervisor's CAO MCP server. The Reviewer plugin
management switch does not stop plugin MCP projection, and complete effective
Reviewer isolation and per-role environment delivery remain unverified. These
findings are not authorization to launch any agent.

The evaluated candidate remains
`f31e6163042f23407c129ddeb9657168878fe31d` in
`~/.local/state/orches-agents/candidate-07a`. All tests below used synthetic
data; no provider, MCP server, agent, or inference was launched. A dedicated
HOME is configuration isolation, not an OS security sandbox.

## Supervisor delegation

The candidate's `utils/delegation.py` resolves an omitted Supervisor
`delegateTools` to `["*"]`; it unions any explicit declaration with the
Supervisor's own effective grants. An owner-only candidate-only copy is at
`candidate-07a/task-07a1/supervisor-07a1.md`; its schema validation passed. It
retains the production profile except for its distinct name and:

```yaml
delegateTools:
  - fs_*
  - execute_bash
```

The effective ceiling is `@cao-mcp-server`, `fs_read`, `fs_list`, `fs_*`,
`execute_bash`: the first three come from the parent's own allowlist. Thus
adding them explicitly is redundant. `fs_*` covers the filesystem atoms in the
candidate comparator, and the two declared entries suffice for the existing
Worker's `fs_*` and `execute_bash`. This is a minimal declaration for these
profiles under the resolver's semantics, not a proof that the resulting
capabilities are safe.

Actual candidate `bound_child` and profile resolution were exercised:

| Synthetic request | Result |
| --- | --- |
| Existing Planner, Worker, Reviewer | Accepted; resolved allowlists and child ceilings preserved |
| `*`, `web_fetch`, `web_search`, `discovery`, `@other-plugin`, `@other-plugin/tool` | Rejected |
| Nested Supervisor declaring `*` | Capped to the parent ceiling; subsequent `web_fetch` rejected |
| Child requesting `@cao-mcp-server` | **Accepted** |

The final result is a blocker, not an attempted negative-test pass. A whole
server grant includes CAO delegation and workflow tools; the comparator cannot
distinguish the intended Worker from a different profile with that grant.
Trusted profile selection and a separately enforced role policy are needed.
The Worker shell may reach host files and network regardless of CAO's tool
vocabulary; a worktree is not containment.

The upstream provider-free delegation, terminal, workflow and MCP remote test
files ran **153 tests, all passing**, with three deprecation warnings. The
terminal tests use real isolated SQLite rows with provider, tmux and FIFO
mocked, including three-generation laundering, caller overrides, remote
assertions and workflow bounding. The MCP tests exercise mocked forwarding and
handoff; workflow tests exercise caller forwarding. The project-specific ceiling
matrix above used `bound_child` directly; it was not run end-to-end through
every creation path. Source inspection shows the MCP precheck and terminal
service reuse the comparator, but this is not proof of all possible bypasses.
Operator-shaped creates without a caller are deliberately treated as operator
authority; the local API and caller identity must therefore be protected, not
treated as an authenticated boundary merely because a ceiling exists.

## Reviewer plugin and MCP boundary

`agent_plugins/gate.py` gates the plugin management CLI/API with
`CAO_AGENT_PLUGINS_ENABLED`, default off. `agent_plugins/mcp_delivery.py`
separately enumerates installed plugin records and merges their servers into
installed profiles; `providers/codex.py` invokes this merge when building the
launch command. With the management flag unset and a mocked synthetic plugin
delivery, the actual Reviewer command builder emitted an MCP server override.
No server binary was executed. This verifies projection even with the
management gate off, not discovery from a real plugin package.

The candidate avoids automatically adding plugin-provided server names to the
CAO allowlist; that does not prevent their projection into Codex configuration.
CAO's own MCP server has caller-based checks for its own tools, but that is not
evidence that a separate projected server's tools are mediated by CAO.
Whether Codex actually starts this server, exposes its tools to a model, or
confines its process under the intended shell sandbox was **not tested**.
Do not claim either access or denial. Candidate event plugins are a different
mechanism: `plugins/registry.py` discovers Python `cao.plugins` entry points,
loads and sets them up, and can register MCP surfaces. The agent-plugin
management flag does not establish that those entry points are disabled.
Their effective contributions were not runtime-audited.

The TASK 07A synthetic Codex precedence experiments found that an empty MCP
map does not erase a base server; a named `enabled = false` worked for that
known server, but trusted-project configuration and CLI overrides could
re-enable it. A denylist of known names cannot exclude unknown servers.

## Isolated Codex environment and overrides

Under the candidate-only `task-07a1/` directory, separate synthetic
`reviewer-codex/` and `supervisor-codex/` homes were created. The Reviewer home
contains an empty `config.toml` and a named Reviewer layer with read-only
sandbox, `approval_policy = "never"` and disabled web search. It contains no
authentication. `codex mcp list --json` from a synthetic project returned no
Reviewer servers and one Supervisor-only fake server; it did not execute the
server. A fresh private tmux server inherited the synthetic Supervisor home;
an explicit `env CODEX_HOME=...` on a synthetic subprocess selected the
Reviewer home. Only that private tmux server was stopped.

This demonstrates process-level substitution, **not** that CAO reliably
delivers per-role homes through every assign, handoff, workflow, reuse and
tmux path. Terminal service has an `env_vars` mechanism and merges session
and explicit environment, but its use for all Reviewer paths is unverified;
no role-bound immutable `CODEX_HOME` enforcement was established. No personal
configuration, credentials, hooks or plugins were inspected. Real
authentication would require a separately approved, supported provisioning
method for the isolated identity; it was neither designed in detail nor
implemented here.

Command-builder probes preserved the expected Codex models and efforts and
named profiles without `--yolo`, and preserved the exact Worker free
`opencode/deepseek-v4.1-flash-free#max` argument. A synthetic caller override
of Reviewer model and effort won. A synthetic `allowed_tools=["*"]` caused the
builder to discard the Reviewer named profile and emit `--yolo`; **the command
was not executed**. Delegation checks bound a child allowlist and cap its
declared ceiling when an authoritative parent is supplied; this does not
constrain an operator launch. The named Codex profile and MCP declarations
come from the selected mutable profile; plugin projection and Codex's
higher-priority config can add or override MCP entries. A blanket claim that
these settings are immutable would be false.

## Proposed fail-closed gate, not implemented

Before any future launch, a trusted admission boundary must verify the exact
candidate revision, role/profile identity and immutable content, recorded
parent ceiling and child allowlist, permitted creation path, and the complete
effective configuration and environment. It must reject unknown servers,
plugin and event-plugin contributions, trusted-project overrides, unexpected
hooks, unrestricted grants, missing named security layers, non-approved
model/effort overrides and any Worker model other than the free pinned variant.
It must account for all alternate routes and protect against changes between
inspection and use. Failure to enumerate any relevant source must deny launch.
This is a design requirement, **not a tested or implemented gate**; the
candidate's management flag, empty MCP map, and named profile do not provide
it. No supported complete isolation strategy was established in this task.

## Verification and limitations

- Candidate-only profile schema validation: exit 0.
- Candidate delegation matrix and synthetic plugin command injection: exit 0;
  direct probes as described above.
- Four upstream delegation-related suites: 153 passed, exit 0. They use mocks
  and synthetic fixtures; no real remote node was contacted.
- Synthetic dedicated Codex homes and private tmux subprocess: exit 0.
- Four role command-builder/routing checks and synthetic override probe: exit
  0; no built command was executed.
- `bash -n scripts/doctor.sh scripts/cao-env.sh`: exit 0.
  `bash scripts/doctor.sh`: exit 0, 42 PASS, four expected WARN, zero FAIL.
- `git diff --check`: exit 0; the new untracked report is not included in that
  Git check. The local Markdown link/anchor check passed 48 references.
- Active `scripts/cao-env.sh cao --version` reported 2.5.3; installed
  Supervisor, Planner and Reviewer profile and named-layer copies matched the
  repository, and the Worker was not installed. These checks do not prove
  byte-for-byte identity of the entire active runtime or credential stores.
- The upstream suites can be rerun with candidate Python and pytest against
  `test/utils/test_delegation.py`, `test/services/test_delegation_ceiling.py`,
  `test/services/test_workflow_delegation.py`, and
  `test/mcp_server/test_delegation_remote.py`, under a clean synthetic
  HOME/XDG/CAO/Codex environment. Use a **new** candidate-only pytest
  `--basetemp` path: pytest deletes its specified base directory. No new
  project test files were added; the project-specific matrix and environment
  probes were one-off checks, not a reusable regression suite.
- Live provider initialization, MCP server startup, model-visible tools,
  provider sandbox containment, full effective configuration enumeration,
  real per-role CAO delivery, and inference remain unverified. No future live
  test is authorized by this report; such a test requires explicit approval,
  controlled test identities, non-sensitive instrumentation and a separate
  cost and access review.

The TASK 07A incident remains recorded in
[the candidate report](candidate-evaluation-report.md): signature inspection
unintentionally created `~/.gnupg` and `~/.gnupg/pubring.kbx`. Neither was
modified or removed in this task; no signature check was attempted. Any future
check must use a dedicated `GNUPGHOME` in the evaluation directory.
