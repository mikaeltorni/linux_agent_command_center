#!/usr/bin/env bash
# repo_paths.sh — Stable repository path resolution for generated launchers.
#
# The installer bakes absolute paths (most importantly the `.env` holding
# provider API keys) into the launchers it writes to ~/.local/bin. Those
# launchers outlive the installer run, so any path baked from a disposable task
# worktree breaks the command as soon as that worktree is removed — the launcher
# then reports a missing key and refuses to start.
#
# Git keeps the common directory of both the primary checkout and all of its
# linked worktrees at `<primary-checkout>/.git`. Resolving through that
# directory maps any worktree back to the long-lived checkout, so `bash
# install.sh` from a task worktree still bakes the stable path.
#
# Components:
#   - acc_primary_checkout(): map a checkout (possibly a linked worktree) to
#     the primary checkout that owns it.
#   - acc_project_env_file(): resolve the primary checkout's `.env` file.
#
# Sourced by the launcher-writing libraries (openrouter_codex.sh,
# nvidia_codex.sh, codex_agent_tracker.sh). Depends on: `git` when available and
# the optional installer `log` helper; both are used best-effort so the helper
# stays usable in non-Git standalone installs.

# acc_primary_checkout CHECKOUT — print the primary checkout owning CHECKOUT.
#
# Parameters:
#   CHECKOUT — absolute path to a repository checkout or linked worktree.
#
# Prints CHECKOUT unchanged when it is not inside a Git repository, when `git`
# is unavailable, or when the common directory is not a plain `<repo>/.git`
# directory (bare/`--separate-git-dir` layouts), so standalone installs keep
# working.
acc_primary_checkout() {
  local checkout="$1" common_dir primary
  if command -v git >/dev/null 2>&1 \
    && common_dir="$(git -C "$checkout" rev-parse --git-common-dir 2>/dev/null)" \
    && [ -n "$common_dir" ]; then
    if [[ "$common_dir" != /* ]]; then
      common_dir="$checkout/$common_dir"
    fi
    if [ "$(basename -- "$common_dir")" = ".git" ]; then
      primary="$(cd -P -- "$(dirname -- "$common_dir")" 2>/dev/null && pwd)" || primary=""
      if [ -n "$primary" ]; then
        printf '%s\n' "$primary"
        return 0
      fi
    fi
  fi
  printf '%s\n' "$checkout"
}

# acc_project_env_file CHECKOUT — print the `.env` path to bake into launchers.
#
# Parameters:
#   CHECKOUT — absolute path to the Agent Command Center checkout the installer
#              is running from (may be a linked task worktree).
#
# Always resolves to the primary checkout's `.env` so generated launchers keep
# finding provider credentials after task worktrees are pruned.
acc_project_env_file() {
  local checkout="$1" primary
  primary="$(acc_primary_checkout "$checkout")"
  if [ "$primary" != "$checkout" ] && declare -F log >/dev/null 2>&1; then
    log "info" "Resolved credential checkout '$checkout' to primary checkout '$primary'"
  fi
  printf '%s/.env\n' "$primary"
}
