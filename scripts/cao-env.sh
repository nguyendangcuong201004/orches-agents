#!/usr/bin/env bash
#
# scripts/cao-env.sh - pin CAO to the project's secure ext4 runtime directory.
#
# CAO's default home is ~/.aws/cli-agent-orchestrator. On this workstation
# ~/.aws is a symlink to the Windows 9p filesystem, where CAO's requested 0700
# mode is observed as 0777. TASK 03 therefore pins every CAO process to a
# directory on the WSL ext4 filesystem that the current user owns.
#
# Source this file to export the variables into the current shell:
#
#   . scripts/cao-env.sh          # export CAO_HOME_DIR and helpers
#   cao-server --host 127.0.0.1 --port 9889
#
# Or run a command through it so `cao`, `cao-server`, and their MCP
# subprocesses all resolve the same runtime directory:
#
#   scripts/cao-env.sh cao profile list
#   scripts/cao-env.sh cao profile validate profiles/supervisor.md
#   scripts/cao-env.sh codex-install
#
# It never reads credentials, never prints environment values, and never
# modifies shell startup files.
#
# Exit status:
#   0 - the runtime directory is usable
#   1 - the runtime directory is unusable or unsafe
#
set -u

# Resolve the project root from this script's location, not from the caller's
# working directory, so `scripts/cao-env.sh cao ...` works from anywhere.
# `${BASH_SOURCE[0]:-$0}` keeps the file sourceable under `set -u` in shells
# that do not define BASH_SOURCE (zsh sets $0 to the sourced file's path).
ORCHES_CAO_SOURCE="${BASH_SOURCE[0]:-$0}"
ORCHES_CAO_SCRIPT_DIR="$(cd -- "$(dirname -- "$ORCHES_CAO_SOURCE")" && pwd)"
ORCHES_PROJECT_ROOT="$(cd -- "$ORCHES_CAO_SCRIPT_DIR/.." && pwd)"

# The active CAO home. Override with CAO_HOME_DIR only for a deliberate,
# reviewed relocation; the doctor compares the active value against this pin.
ORCHES_CAO_DEFAULT_HOME="$HOME/.local/state/orches-agents/cao"
export CAO_HOME_DIR="${CAO_HOME_DIR:-$ORCHES_CAO_DEFAULT_HOME}"

# The Codex home holds the named profile layers. Installing there is the only
# write this script performs outside the project, and only on `codex-install`.
ORCHES_CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"

orches_cao_warn() {
  printf 'cao-env: %s\n' "$1" >&2
}

# Report whether this file is being sourced rather than executed, in both Bash
# and zsh. Bash exposes BASH_SOURCE; zsh reports the eval context instead.
orches_cao_is_sourced() {
  if [ -n "${ZSH_VERSION:-}" ]; then
    case "${ZSH_EVAL_CONTEXT:-}" in
      *:file*) return 0 ;;
      *) return 1 ;;
    esac
  fi
  [ "$ORCHES_CAO_SOURCE" != "$0" ]
}

# Create the runtime directory and restrict it to the owner.
#
# `umask 077` makes intermediate directories owner-only too, so a fresh
# install cannot briefly expose the DB, logs, or profile store. CAO itself
# also requests 0700, but it cannot fix a parent it did not create.
orches_cao_prepare_home() {
  local home_dir="$1"
  local created=0

  if [ ! -d "$home_dir" ]; then
    created=1
    if ! (umask 077 && mkdir -p -- "$home_dir"); then
      orches_cao_warn "cannot create CAO home: $home_dir"
      return 1
    fi
  fi

  if [ ! -O "$home_dir" ]; then
    orches_cao_warn "CAO home is not owned by the current user: $home_dir"
    return 1
  fi

  # Tighten the directory itself. Subdirectories are created by CAO with the
  # modes it wants; only enforce owner-only access on the root when we created
  # it, so a deliberate operator mode is not silently clobbered on every run.
  if [ "$created" = "1" ] || [ ! -r "$home_dir" ]; then
    chmod 700 -- "$home_dir" 2>/dev/null || {
      orches_cao_warn "cannot restrict permissions on CAO home: $home_dir"
      return 1
    }
  fi

  return 0
}

# Print the effective mode of the CAO home as three octal digits.
orches_cao_home_mode() {
  local home_dir="${1:-$CAO_HOME_DIR}"
  stat -c '%a' -- "$home_dir" 2>/dev/null || printf 'unknown\n'
}

# Report whether the CAO home is on an ext4 mount rather than the 9p Windows
# filesystem. Returns 1 when the filesystem type cannot be determined.
orches_cao_home_fstype() {
  local home_dir="${1:-$CAO_HOME_DIR}"
  df -T -- "$home_dir" 2>/dev/null | awk 'NR==2 {print $2}'
}

# Install the repository's named Codex profile layers into the Codex home.
#
# Only the three files this project owns are written. They overwrite files of the
# same name (which this project created) and leave every other Codex setting,
# including config.toml, untouched. Each file is written with mode 0600.
orches_codex_install_profiles() {
  local src_dir="$ORCHES_PROJECT_ROOT/profiles/codex"
  local dest_dir="$ORCHES_CODEX_HOME"
  local name src dest tmp
  local installed=0

  if [ ! -d "$src_dir" ]; then
    orches_cao_warn "Codex profile sources missing: $src_dir"
    return 1
  fi

  if [ ! -d "$dest_dir" ]; then
    orches_cao_warn "Codex home does not exist: $dest_dir"
    orches_cao_warn "Install the Codex CLI and sign in before installing profiles."
    return 1
  fi

  for name in orches_supervisor orches_planner orches_reviewer; do
    src="$src_dir/$name.config.toml"
    dest="$dest_dir/$name.config.toml"

    if [ ! -f "$src" ]; then
      orches_cao_warn "missing profile source: $src"
      return 1
    fi

    # Preserve unchanged layers, including their inode and timestamps.
    if [ -f "$dest" ] && [ ! -L "$dest" ] &&
      cmp -s -- "$src" "$dest" && [ "$(stat -c '%a' -- "$dest")" = "600" ]; then
      installed=$((installed + 1))
      continue
    fi

    # Write through a temporary file in the destination directory so an
    # interrupted copy cannot leave a half-written security profile in place.
    tmp="$(mktemp "$dest_dir/.$name.XXXXXX")" || {
      orches_cao_warn "cannot create a temporary file in $dest_dir"
      return 1
    }
    if ! cp -- "$src" "$tmp" || ! chmod 600 -- "$tmp" || ! mv -f -- "$tmp" "$dest"; then
      rm -f -- "$tmp"
      orches_cao_warn "failed to install $dest"
      return 1
    fi
    installed=$((installed + 1))
  done

  printf 'Installed %d Codex profile layer(s) into %s\n' "$installed" "$dest_dir"
  return 0
}

# `codex-install` is handled before the generic dispatcher so it does not need
# a Codex model request or an authenticated account.
case "${1:-}" in
  codex-install)
    orches_cao_prepare_home "$CAO_HOME_DIR" || exit 1
    orches_codex_install_profiles || exit 1
    exit 0
    ;;
  home)
    orches_cao_prepare_home "$CAO_HOME_DIR" || exit 1
    printf 'CAO_HOME_DIR=%s\n' "$CAO_HOME_DIR"
    printf 'mode=%s\n' "$(orches_cao_home_mode)"
    printf 'fs=%s\n' "$(orches_cao_home_fstype)"
    exit 0
    ;;
  --help | -h)
    # Print the leading comment block (everything after the shebang up to the
    # first non-comment line) without relying on a hardcoded line range.
    awk 'NR==1 {next} /^#/ {sub(/^# ?/, ""); print; next} {exit}' "$ORCHES_CAO_SOURCE"
    exit 0
    ;;
esac

# Warn instead of failing here: a relocated home that is merely misconfigured
# should not block a read-only inspection command. Commands that write will
# fail on their own, and the doctor reports the condition as a FAIL.
if ! orches_cao_prepare_home "$CAO_HOME_DIR"; then
  orches_cao_warn "continuing, but CAO writes may fail"
fi

# Dispatch: with no arguments, export the environment into the caller's shell.
if [ "$#" -eq 0 ]; then
  # shellcheck disable=SC2317  # reached only when executed, not sourced
  if ! orches_cao_is_sourced; then
    printf 'CAO_HOME_DIR=%s\n' "$CAO_HOME_DIR"
    printf 'Source this file to export it: . scripts/cao-env.sh\n'
  fi
  return 0 2>/dev/null || exit 0
fi

exec "$@"
