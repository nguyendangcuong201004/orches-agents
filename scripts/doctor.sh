#!/usr/bin/env bash
#
# scripts/doctor.sh - read-only environment diagnostics for orches-agents.
#
# Checks tool availability and versions needed by AWS CLI Agent Orchestrator
# (CAO) and this project's agent stack. It never installs, modifies, or
# authenticates anything, and it never prints environment variable values or
# credential contents.
#
# Exit status:
#   0 - no FAIL results (WARN results may still be present)
#   1 - at least one FAIL result
#
# Usage:
#   bash scripts/doctor.sh
#
set -u

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT" || exit 1

# CAO version pinned during TASK 02. Update only with a reviewed upgrade.
CAO_PINNED_VERSION="2.5.3"

if [ -t 1 ]; then
  C_PASS=$'\033[32m'
  C_WARN=$'\033[33m'
  C_FAIL=$'\033[31m'
  C_BOLD=$'\033[1m'
  C_RESET=$'\033[0m'
else
  C_PASS=""
  C_WARN=""
  C_FAIL=""
  C_BOLD=""
  C_RESET=""
fi

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0

pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  printf '%s[PASS]%s %-24s %s\n' "$C_PASS" "$C_RESET" "$1" "$2"
}

warn() {
  WARN_COUNT=$((WARN_COUNT + 1))
  printf '%s[WARN]%s %-24s %s\n' "$C_WARN" "$C_RESET" "$1" "$2"
}

fail() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  printf '%s[FAIL]%s %-24s %s\n' "$C_FAIL" "$C_RESET" "$1" "$2"
}

info() {
  printf '%-32s %s\n' "$1" "$2"
}

section() {
  printf '\n%s== %s ==%s\n' "$C_BOLD" "$1" "$C_RESET"
}

have() {
  command -v "$1" >/dev/null 2>&1
}

# version_ge A B -> true when A >= B. Uses GNU sort -V (available on Ubuntu).
version_ge() {
  [ -n "${1:-}" ] && [ -n "${2:-}" ] || return 1
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" = "$2" ]
}

# Print the first semantic version found in a command's output.
first_version() {
  "$@" 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1
}

printf '%sorches-agents environment doctor%s\n' "$C_BOLD" "$C_RESET"
printf '%s\n' "Read-only diagnostics. Credentials and environment values are not inspected."
printf '%s\n' "Project root: $PROJECT_ROOT"

# ---------------------------------------------------------------------------
section "System"
# ---------------------------------------------------------------------------
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  info "Distribution" "${PRETTY_NAME:-unknown}"
else
  info "Distribution" "unknown (no /etc/os-release)"
fi

info "Kernel" "$(uname -r 2>/dev/null || echo unknown)"
if grep -qi microsoft /proc/version 2>/dev/null; then
  info "Platform" "WSL2"
else
  info "Platform" "Linux (not WSL)"
fi

# ---------------------------------------------------------------------------
section "Core toolchain"
# ---------------------------------------------------------------------------
if have git; then
  GIT_VERSION="$(git --version 2>/dev/null | awk '{print $3}')"
  pass "git" "${GIT_VERSION:-installed}"
else
  fail "git" "not found on PATH"
fi

PYTHON_VERSION=""
if have python3; then
  PYTHON_VERSION="$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
fi

if [ -z "$PYTHON_VERSION" ]; then
  fail "python3" "not found on PATH"
elif version_ge "$PYTHON_VERSION" "3.11"; then
  pass "python3" "$PYTHON_VERSION (CAO requires 3.11+)"
else
  warn "python3 (default)" "$PYTHON_VERSION is below CAO's documented 3.11+ requirement"

  COMPAT_PYTHON=""
  # Prefer stable, widely supported runtimes over the newest interpreter.
  for candidate in python3.13 python3.12 python3.11 python3.14; do
    if have "$candidate"; then
      CANDIDATE_VERSION="$("$candidate" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
      if version_ge "$CANDIDATE_VERSION" "3.11"; then
        COMPAT_PYTHON="$candidate ($CANDIDATE_VERSION)"
        break
      fi
    fi
  done

  if [ -n "$COMPAT_PYTHON" ]; then
    pass "python (CAO runtime)" "$COMPAT_PYTHON available for the isolated CAO tool environment"
  else
    fail "python (CAO runtime)" "no Python 3.11+ interpreter found"
  fi
fi

if have uv; then
  UV_VERSION="$(uv --version 2>/dev/null | awk '{print $2}')"
  pass "uv" "${UV_VERSION:-installed}"
else
  fail "uv" "not found on PATH (required to install and run CAO)"
fi

if have uvx; then
  UVX_VERSION="$(uvx --version 2>/dev/null | awk '{print $2}')"
  pass "uvx" "${UVX_VERSION:-installed}"
else
  warn "uvx" "not found on PATH (ships with uv; usually optional)"
fi

if have tmux; then
  TMUX_VERSION="$(tmux -V 2>/dev/null | sed -E 's/^tmux[[:space:]]+//')"
  TMUX_PATH="$(command -v tmux)"
  if version_ge "$TMUX_VERSION" "3.3"; then
    pass "tmux" "$TMUX_VERSION at $TMUX_PATH (CAO requires 3.3+)"
  else
    fail "tmux" "$TMUX_VERSION at $TMUX_PATH is below CAO's required 3.3+"
  fi

  # The Ubuntu package is intentionally preserved. Report it when shadowed.
  if [ -x /usr/bin/tmux ] && [ "$TMUX_PATH" != "/usr/bin/tmux" ]; then
    SYSTEM_TMUX_VERSION="$(/usr/bin/tmux -V 2>/dev/null | sed -E 's/^tmux[[:space:]]+//')"
    info "system tmux (shadowed)" "${SYSTEM_TMUX_VERSION:-unknown} at /usr/bin/tmux (unmodified)"
  fi
else
  fail "tmux" "not found on PATH (CAO requires 3.3+)"
fi

if have node; then
  NODE_VERSION="$(node --version 2>/dev/null | sed 's/^v//')"
  if version_ge "$NODE_VERSION" "18"; then
    pass "node" "$NODE_VERSION (OpenCode requires 18+)"
  else
    fail "node" "$NODE_VERSION is below OpenCode's required 18+"
  fi
else
  warn "node" "not found on PATH (needed for Node-based provider CLIs)"
fi

if have npm; then
  NPM_VERSION="$(npm --version 2>/dev/null)"
  pass "npm" "${NPM_VERSION:-installed}"
else
  warn "npm" "not found on PATH (only needed to install Node-based CLIs)"
fi

# ---------------------------------------------------------------------------
section "AI provider CLIs"
# ---------------------------------------------------------------------------
if have claude; then
  CLAUDE_VERSION="$(first_version claude --version)"
  pass "claude" "${CLAUDE_VERSION:-installed} (optional; not in the active architecture)"
else
  warn "claude" "not found on PATH (optional future provider; auth not checked)"
fi

if have opencode; then
  OPENCODE_VERSION="$(first_version opencode --version)"
  pass "opencode" "${OPENCODE_VERSION:-installed} (Worker provider; CAO support is experimental)"
else
  warn "opencode" "not found on PATH (Worker provider; auth not checked)"
fi

if have codex; then
  CODEX_VERSION="$(first_version codex --version)"
  pass "codex" "${CODEX_VERSION:-installed} (Supervisor and Planner provider)"
else
  warn "codex" "not found on PATH (Supervisor and Planner provider; auth not checked)"
fi

PROVIDER_COUNT=0
have claude && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))
have opencode && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))
have codex && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))

if [ "$PROVIDER_COUNT" -gt 0 ]; then
  pass "provider availability" "$PROVIDER_COUNT of 3 known provider CLIs found; CAO needs at least one"
else
  fail "provider availability" "no supported provider CLI found; CAO needs at least one"
fi

# The active Supervisor and Planner both use Codex. A missing codex binary is
# reported as a WARN above; make the consequence explicit without failing a
# repository that is being set up from scratch.
if ! have codex; then
  warn "active provider" "codex is required by the installed Supervisor and Planner profiles"
fi

# ---------------------------------------------------------------------------
section "CAO"
# ---------------------------------------------------------------------------
if have cao; then
  CAO_VERSION="$(cao --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1)"
  CAO_PATH="$(command -v cao)"

  if [ -z "$CAO_VERSION" ]; then
    fail "cao" "found at $CAO_PATH but the version could not be determined"
  elif [ "$CAO_VERSION" = "$CAO_PINNED_VERSION" ]; then
    pass "cao" "$CAO_VERSION at $CAO_PATH (pinned)"
  else
    warn "cao" "$CAO_VERSION at $CAO_PATH differs from the pinned $CAO_PINNED_VERSION"
  fi

  # The uv tool entry point is a script whose shebang names the isolated runtime.
  CAO_PYTHON="$(head -n 1 "$CAO_PATH" 2>/dev/null | sed -E 's/^#![[:space:]]*//')"
  if [ -n "$CAO_PYTHON" ] && [ -x "$CAO_PYTHON" ]; then
    CAO_PYTHON_VERSION="$("$CAO_PYTHON" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
    if version_ge "$CAO_PYTHON_VERSION" "3.11"; then
      pass "cao runtime" "$CAO_PYTHON_VERSION at $CAO_PYTHON (isolated)"
    else
      fail "cao runtime" "$CAO_PYTHON_VERSION at $CAO_PYTHON is below CAO's 3.11+ requirement"
    fi
  else
    warn "cao runtime" "could not inspect the entry-point interpreter"
  fi
else
  fail "cao" "not found on PATH; install the pinned release with uv (see docs/setup.md)"
fi

if have cao-server; then
  pass "cao-server" "$(command -v cao-server)"
else
  fail "cao-server" "not found on PATH; reinstall the CAO uv tool"
fi

# ---------------------------------------------------------------------------
section "CAO runtime directory"
# ---------------------------------------------------------------------------
# The pinned ext4 home. CAO's default (~/.aws/cli-agent-orchestrator) resolves to
# the Windows 9p filesystem on this host, where CAO's requested 0700 is observed
# as 0777. `scripts/cao-env.sh` exports this value; the doctor reports the
# difference rather than silently accepting either.
EXPECTED_CAO_HOME="$HOME/.local/state/orches-agents/cao"
ACTIVE_CAO_HOME="${CAO_HOME_DIR:-$EXPECTED_CAO_HOME}"

info "CAO_HOME_DIR" "$ACTIVE_CAO_HOME"

if [ "$ACTIVE_CAO_HOME" = "$EXPECTED_CAO_HOME" ]; then
  pass "cao home pin" "matches the project pin"
else
  warn "cao home pin" "CAO_HOME_DIR is not the pinned directory ($EXPECTED_CAO_HOME)"
fi

if [ -d "$ACTIVE_CAO_HOME" ]; then
  CAO_HOME_MODE="$(stat -c '%a' "$ACTIVE_CAO_HOME" 2>/dev/null)"
  CAO_HOME_OWNER="$(stat -c '%U' "$ACTIVE_CAO_HOME" 2>/dev/null)"
  CAO_HOME_FS="$(df -T -- "$ACTIVE_CAO_HOME" 2>/dev/null | awk 'NR==2 {print $2}')"

  if [ "$CAO_HOME_OWNER" = "$(id -un)" ]; then
    pass "cao home owner" "$CAO_HOME_OWNER"
  else
    fail "cao home owner" "${CAO_HOME_OWNER:-unknown} is not the current user"
  fi

  if [ "$CAO_HOME_MODE" = "700" ]; then
    pass "cao home mode" "0700 (owner-only)"
  else
    fail "cao home mode" "${CAO_HOME_MODE:-unknown}; expected 700"
  fi

  case "$CAO_HOME_FS" in
    ext4 | xfs | btrfs | zfs)
      pass "cao home filesystem" "$CAO_HOME_FS (POSIX permissions enforced)"
      ;;
    9p | drvfs | cifs | ntfs | vfat | "")
      fail "cao home filesystem" "${CAO_HOME_FS:-unknown}; CAO state must not live on a Windows mount"
      ;;
    *)
      warn "cao home filesystem" "$CAO_HOME_FS (unexpected; verify permissions are enforced)"
      ;;
  esac
else
  fail "cao home" "$ACTIVE_CAO_HOME does not exist; run 'bash scripts/cao-env.sh home'"
fi

# ---------------------------------------------------------------------------
section "Agent profiles"
# ---------------------------------------------------------------------------
# Validation is read-only: it parses frontmatter against CAO's schema and never
# starts a provider. It runs against the repository copies so an uninstalled or
# stale store copy is visible.
if have cao; then
  for profile in supervisor planner worker reviewer; do
    PROFILE_FILE="$PROJECT_ROOT/profiles/$profile.md"
    if [ ! -f "$PROFILE_FILE" ]; then
      fail "profile $profile" "profiles/$profile.md is missing"
      continue
    fi

    PROFILE_OUTPUT="$(CAO_HOME_DIR="$ACTIVE_CAO_HOME" cao profile validate "$PROFILE_FILE" 2>&1)"
    PROFILE_STATUS=$?
    # The Planner uses a project-defined custom role, which CAO reports as an
    # advisory warning. Treat it as resolved only when settings.json actually
    # defines it; a role name with no definition is a real misconfiguration and
    # would fail at launch, so it is reported as a FAIL rather than a WARN.
    PROFILE_WARNINGS="$(printf '%s' "$PROFILE_OUTPUT" | grep '\[warn\]' || true)"
    UNRESOLVED_WARNINGS="$PROFILE_WARNINGS"
    UNDEFINED_ROLE=0
    if printf '%s' "$PROFILE_WARNINGS" | grep -q "not a built-in CAO role"; then
      ROLE_NAME="$(awk -F': *' '/^role:/{print $2; exit}' "$PROFILE_FILE")"
      if CAO_HOME_DIR="$ACTIVE_CAO_HOME" cao config get agents.roles 2>/dev/null | grep -q "\"$ROLE_NAME\""; then
        UNRESOLVED_WARNINGS="$(printf '%s' "$PROFILE_WARNINGS" | grep -v 'not a built-in CAO role' || true)"
      else
        UNDEFINED_ROLE=1
        fail "role $profile" "custom role '${ROLE_NAME:-unknown}' is not defined in settings.json"
      fi
    fi

    if [ "$PROFILE_STATUS" -ne 0 ] || printf '%s' "$PROFILE_OUTPUT" | grep -q '\[error\]'; then
      fail "profile $profile" "failed CAO schema validation"
    elif [ "$UNDEFINED_ROLE" -eq 1 ]; then
      : # already reported as a FAIL above
    elif [ -n "$UNRESOLVED_WARNINGS" ]; then
      warn "profile $profile" "valid with unresolved warnings (see 'cao profile validate')"
    else
      pass "profile $profile" "valid"
    fi

    if [ -f "$ACTIVE_CAO_HOME/agent-store/$profile.md" ]; then
      pass "installed $profile" "$ACTIVE_CAO_HOME/agent-store/$profile.md"
    elif [ "$profile" = "worker" ]; then
      # Deliberate: installation is blocked until the OpenCode config-isolation
      # and v2 launch-path blockers are resolved. See docs/model-routing.md §5.
      warn "installed worker" "intentionally not installed; upstream blockers (see docs/model-routing.md)"
    else
      warn "installed $profile" "not installed; run 'bash scripts/cao-env.sh cao install ./profiles/$profile.md'"
    fi
  done

  # The security floors are enforced by Codex, not by prompt text. Check the
  # installed layers directly so a hand-edited file is caught here.
  CODEX_PROFILE_DIR="${CODEX_HOME:-$HOME/.codex}"
  for profile in orches_supervisor orches_planner orches_reviewer; do
    SEC_FILE="$CODEX_PROFILE_DIR/$profile.config.toml"
    if [ ! -f "$SEC_FILE" ]; then
      fail "codex $profile" "missing $SEC_FILE (run 'bash scripts/cao-env.sh codex-install')"
      continue
    fi

    SEC_MODE="$(stat -c '%a' "$SEC_FILE" 2>/dev/null)"
    if grep -qE '^[[:space:]]*sandbox_mode[[:space:]]*=[[:space:]]*"read-only"' "$SEC_FILE" &&
      grep -qE '^[[:space:]]*approval_policy[[:space:]]*=[[:space:]]*"never"' "$SEC_FILE"; then
      if [ "$SEC_MODE" = "600" ]; then
        pass "codex $profile" "read-only sandbox, never-ask approval, mode 0600"
      else
        warn "codex $profile" "security settings present but mode is ${SEC_MODE:-unknown} (expected 600)"
      fi
    else
      fail "codex $profile" "does not enforce sandbox_mode=read-only with approval_policy=never"
    fi
  done

  # A "*" allowlist makes CAO ignore codexProfile and launch with --yolo.
  # Match only a list entry that is exactly '*', optionally quoted, so a
  # comment containing an asterisk does not trip the check.
  for profile in supervisor planner worker reviewer; do
    PROFILE_FILE="$PROJECT_ROOT/profiles/$profile.md"
    [ -f "$PROFILE_FILE" ] || continue
    if awk '/^allowedTools:/{f=1;next} /^[A-Za-z]/{f=0} f' "$PROFILE_FILE" |
      grep -qE '^[[:space:]]*-[[:space:]]*["'\'']?\*["'\'']?[[:space:]]*$'; then
      fail "tool ceiling $profile" "allowedTools contains '*' (forces Codex --yolo)"
    else
      pass "tool ceiling $profile" "no wildcard allowlist"
    fi
  done

  # Parse YAML rather than grepping its spelling: flow lists, aliases and quoted
  # values must not bypass the Reviewer's complete least-privilege policy.
  if [ -x "${CAO_PYTHON:-}" ] && [ -f "$PROJECT_ROOT/profiles/reviewer.md" ]; then
    if "$CAO_PYTHON" - "$PROJECT_ROOT/profiles/reviewer.md" <<'PY'
import sys
import frontmatter

try:
    p = frontmatter.load(sys.argv[1]).metadata
    expected = {
        "name": "reviewer", "description": "Independent code reviewer",
        "provider": "codex", "role": "reviewer", "model": "gpt-6.1-terra",
        "codexProfile": "orches_reviewer",
        "codexConfig": {"model_reasoning_effort": "xhigh"},
        "allowedTools": ["fs_read", "fs_list"],
    }
    if p != expected:
        raise ValueError("unexpected Reviewer fields or permissions")
except Exception as exc:
    print(f"Reviewer policy mismatch: {exc}", file=sys.stderr)
    sys.exit(1)
PY
    then
      pass "reviewer policy" "exact model, effort, named layer, tools; no profile MCP"
    else
      fail "reviewer policy" "unsafe or unexpected Reviewer configuration"
    fi
  else
    fail "reviewer policy" "CAO Python or Reviewer profile unavailable"
  fi

  if [ -f "$ACTIVE_CAO_HOME/agent-store/reviewer.md" ] &&
    cmp -s "$PROJECT_ROOT/profiles/reviewer.md" "$ACTIVE_CAO_HOME/agent-store/reviewer.md"; then
    pass "reviewer store" "matches repository profile"
  else
    fail "reviewer store" "missing or differs from repository profile"
  fi
  REVIEWER_LAYER="$CODEX_PROFILE_DIR/orches_reviewer.config.toml"
  if [ -f "$REVIEWER_LAYER" ] && [ ! -L "$REVIEWER_LAYER" ] &&
    [ -O "$REVIEWER_LAYER" ] && [ "$(stat -c '%a' "$REVIEWER_LAYER")" = "600" ] &&
    cmp -s "$PROJECT_ROOT/profiles/codex/orches_reviewer.config.toml" "$REVIEWER_LAYER"; then
    pass "reviewer layer" "owner-only and matches repository"
  else
    fail "reviewer layer" "missing, unsafe, or differs from repository"
  fi

  # -------------------------------------------------------------------------
  # Worker readiness.
  # -------------------------------------------------------------------------
  # The Worker is configured but deliberately NOT installed: two upstream
  # blockers are recorded in docs/model-routing.md section 5. These checks are
  # read-only and report the blockers rather than hiding them.
  WORKER_FILE="$PROJECT_ROOT/profiles/worker.md"
  if [ -f "$WORKER_FILE" ]; then
    # Policy guard, not a configuration check. The Worker MUST stay on the free
    # model at the `max` variant; a silent switch to a paid model or a dropped
    # variant is exactly the failure this project forbids. A regression here is
    # a FAIL.
    WORKER_MODEL="$(awk '/^model:/{sub(/^model:[[:space:]]*/, ""); gsub(/["'\'']/, ""); print; exit}' "$WORKER_FILE")"
    if [ -z "$WORKER_MODEL" ]; then
      fail "worker model" "profiles/worker.md declares no model"
    elif ! printf '%s' "$WORKER_MODEL" | grep -q -- '-free'; then
      fail "worker model" "'$WORKER_MODEL' is not the free tier; paid fallback is forbidden"
    elif ! printf '%s' "$WORKER_MODEL" | grep -q '#max$'; then
      fail "worker model" "'$WORKER_MODEL' does not pin the max reasoning variant"
    else
      pass "worker model" "$WORKER_MODEL (free tier, max variant)"
    fi

    # Delegating from a Worker would bypass the Supervisor's approval gate.
    # CAO 2.5.3 grants MCP tools per server, so @cao-mcp-server would also
    # authorize assign/handoff/workflow_run. The Worker must not list it.
    if awk '/^allowedTools:/{f=1;next} /^[A-Za-z]/{f=0} f' "$WORKER_FILE" |
      grep -q '@cao-mcp-server'; then
      fail "worker delegation" "allowedTools grants @cao-mcp-server (includes assign/handoff)"
    else
      pass "worker delegation" "no CAO orchestration tools granted"
    fi
  else
    warn "worker profile" "profiles/worker.md is missing"
  fi

  if have opencode; then
    OPENCODE_VERSION="$(first_version opencode --version)"
    case "$OPENCODE_VERSION" in
      2.*)
        # CAO 2.5.3 builds `opencode --agent <id> --model <m>`; the v2 root
        # command accepts neither flag and requires `mini --standalone`.
        warn "opencode generation" "$OPENCODE_VERSION is v2; CAO 2.5.3 launches v1 flags and cannot start a Worker"
        ;;
      1.*)
        pass "opencode generation" "$OPENCODE_VERSION (v1 launch path)"
        ;;
      *)
        warn "opencode generation" "${OPENCODE_VERSION:-unknown}; verify it against CAO 2.5.3"
        ;;
    esac
  fi

  # CAO 2.5.3 hardcodes OPENCODE_CONFIG_DIR to ~/.aws/opencode with no override.
  # On this host that path is a 9p Windows mount that cannot hold POSIX modes,
  # so a Worker install would write state that is not owner-only.
  OPENCODE_CAO_DIR="$HOME/.aws/opencode"
  OPENCODE_CAO_FS="$(df -T -- "$OPENCODE_CAO_DIR" 2>/dev/null | awk 'NR==2 {print $2}')"
  if [ -z "$OPENCODE_CAO_FS" ]; then
    OPENCODE_CAO_FS="$(df -T -- "$HOME/.aws" 2>/dev/null | awk 'NR==2 {print $2}')"
  fi
  case "$OPENCODE_CAO_FS" in
    9p | drvfs | cifs | ntfs | vfat)
      warn "worker isolation" "~/.aws/opencode is on $OPENCODE_CAO_FS; no owner-only mode is possible there"
      ;;
    "")
      warn "worker isolation" "could not determine the filesystem under ~/.aws"
      ;;
    *)
      OPENCODE_CAO_MODE="$(stat -c '%a' "$OPENCODE_CAO_DIR" 2>/dev/null)"
      if [ "$OPENCODE_CAO_MODE" = "700" ]; then
        pass "worker isolation" "$OPENCODE_CAO_FS, mode 0700"
      else
        warn "worker isolation" "$OPENCODE_CAO_FS, mode ${OPENCODE_CAO_MODE:-absent}; CAO does not apply 0700 here"
      fi
      ;;
  esac
else
  warn "agent profiles" "skipped; cao is not installed"
fi

# ---------------------------------------------------------------------------
section "Optional integrations"
# ---------------------------------------------------------------------------
if have gh; then
  GH_VERSION="$(first_version gh --version)"
  pass "gh" "${GH_VERSION:-installed} (needed for the later PR workflow)"
else
  warn "gh" "not found on PATH (optional in Phase 01; needed for PR automation later)"
fi

if have aws; then
  AWS_VERSION="$(first_version aws --version)"
  pass "aws-cli" "${AWS_VERSION:-installed} (optional; CAO is local-first)"
else
  warn "aws-cli" "not found on PATH (optional; not required for local CAO)"
fi

# ---------------------------------------------------------------------------
section "Project repository"
# ---------------------------------------------------------------------------
if have git && git -C "$PROJECT_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  pass "git repository" "initialized"

  CURRENT_BRANCH="$(git -C "$PROJECT_ROOT" branch --show-current 2>/dev/null)"
  if [ "$CURRENT_BRANCH" = "main" ]; then
    pass "default branch" "main"
  else
    warn "default branch" "${CURRENT_BRANCH:-detached HEAD} (expected main)"
  fi
else
  fail "git repository" "not initialized"
fi

if [ -f "$PROJECT_ROOT/scripts/doctor.sh" ] && [ -f "$PROJECT_ROOT/README.md" ]; then
  pass "foundation files" "README.md and scripts/doctor.sh present"
else
  fail "foundation files" "missing README.md or scripts/doctor.sh"
fi

# ---------------------------------------------------------------------------
section "Summary"
# ---------------------------------------------------------------------------
printf 'PASS: %d   WARN: %d   FAIL: %d\n' "$PASS_COUNT" "$WARN_COUNT" "$FAIL_COUNT"
printf '%s\n' "WARN items are non-blocking; FAIL items block CAO setup."
printf '%s\n' "Provider authentication was not checked. No secrets were read or printed."

if [ "$FAIL_COUNT" -gt 0 ]; then
  printf '\n%sEnvironment is not ready.%s Resolve the FAIL items above.\n' "$C_FAIL" "$C_RESET"
  exit 1
fi

if [ "$WARN_COUNT" -gt 0 ]; then
  printf '\n%sEnvironment is usable with warnings.%s Review the WARN items above.\n' "$C_WARN" "$C_RESET"
  exit 0
fi

printf '\n%sAll checks passed.%s\n' "$C_PASS" "$C_RESET"
exit 0
