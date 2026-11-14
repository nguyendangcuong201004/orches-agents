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
    pass "python (CAO runtime)" "$COMPAT_PYTHON available; install CAO with this interpreter"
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
  if version_ge "$TMUX_VERSION" "3.3"; then
    pass "tmux" "$TMUX_VERSION (CAO requires 3.3+)"
  else
    fail "tmux" "$TMUX_VERSION is below CAO's required 3.3+; upgrade before TASK 02"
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
  pass "claude" "${CLAUDE_VERSION:-installed} (Planner provider)"
else
  warn "claude" "not found on PATH (Planner provider; auth not checked)"
fi

if have opencode; then
  OPENCODE_VERSION="$(first_version opencode --version)"
  pass "opencode" "${OPENCODE_VERSION:-installed} (Worker provider; CAO support is experimental)"
else
  warn "opencode" "not found on PATH (Worker provider; auth not checked)"
fi

if have codex; then
  CODEX_VERSION="$(first_version codex --version)"
  pass "codex" "${CODEX_VERSION:-installed} (Reviewer provider)"
else
  warn "codex" "not found on PATH (Reviewer provider; auth not checked)"
fi

PROVIDER_COUNT=0
have claude && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))
have opencode && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))
have codex && PROVIDER_COUNT=$((PROVIDER_COUNT + 1))

if [ "$PROVIDER_COUNT" -gt 0 ]; then
  pass "provider availability" "$PROVIDER_COUNT of 3 target CLIs found; at least one is required by CAO"
else
  fail "provider availability" "no supported provider CLI found; CAO needs at least one"
fi

# ---------------------------------------------------------------------------
section "CAO"
# ---------------------------------------------------------------------------
CAO_PRESENT=0
CAO_SERVER_PRESENT=0
have cao && CAO_PRESENT=1
have cao-server && CAO_SERVER_PRESENT=1

if [ "$CAO_PRESENT" -eq 1 ] && [ "$CAO_SERVER_PRESENT" -eq 1 ]; then
  pass "cao / cao-server" "installed (version not probed; use 'cao --help' to inspect)"
elif [ "$CAO_PRESENT" -eq 0 ] && [ "$CAO_SERVER_PRESENT" -eq 0 ]; then
  warn "cao / cao-server" "not installed; expected before TASK 02"
else
  warn "cao / cao-server" "partial installation detected; verify PATH and reinstall in TASK 02"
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
  printf '\n%sEnvironment is not ready.%s Resolve the FAIL items above before TASK 02.\n' "$C_FAIL" "$C_RESET"
  exit 1
fi

if [ "$WARN_COUNT" -gt 0 ]; then
  printf '\n%sEnvironment is usable with warnings.%s Review the WARN items above.\n' "$C_WARN" "$C_RESET"
  exit 0
fi

printf '\n%sAll checks passed.%s\n' "$C_PASS" "$C_RESET"
exit 0
