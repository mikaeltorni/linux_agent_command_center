#!/usr/bin/env bash
# git_identity.sh — Git/Claude/Codex author identity and attribution setup.
#
# Components:
#   - configure_git_identity(): Re-apply the target user's public Git author
#     identity, disable every harness's commit co-author trailer, and install a
#     global commit-msg sanitizer hook.
#   - uninstall_git_identity(): Remove the installed commit-msg sanitizer hook
#     and the global core.hooksPath pointer this repository set.
#
# Sourced by scripts/install_standalone.sh after the shared helpers. Depends on:
# msg, run_as_target, TARGET_USER, TARGET_HOME. All Git operations run as the
# target user so they edit that user's ~/.gitconfig (never root's), and the
# public identity is read only from `git config --global` — never from Claude,
# OpenAI, GitHub, SSH, or token credentials.
ACC_GIT_IDENTITY_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_GIT_IDENTITY_DIR="$(cd "$ACC_GIT_IDENTITY_LIB_DIR/.." && pwd)"

# configure_git_identity — Apply safe Git/Claude/Codex identity settings.
#   Reads the existing public identity from the target user's global git config,
#   re-applies it explicitly, disables Claude, Codex, Vibe and Cursor commit
#   attribution, and installs a global commit-msg hook that removes AI trailers. It never creates a commit in a real project and never rewrites
#   history. Missing global identity is reported and skipped (it is not the
#   installer's job to invent an author email), and an existing global
#   core.hooksPath is preserved rather than overwritten.
configure_git_identity() {
  msg "Configuring Git/Claude/Codex author identity and attribution"

  local scripts_source="$ACC_GIT_IDENTITY_DIR/scripts"
  local public_name public_email
  public_name="$(run_as_target git config --global --get user.name 2>/dev/null || true)"
  public_email="$(run_as_target git config --global --get user.email 2>/dev/null || true)"

  if [ -z "$public_name" ] || [ -z "$public_email" ]; then
    msg "SKIP git identity: global user.name/user.email not set for $TARGET_USER"
    msg "  Set them first, then re-run: git config --global user.name/.email"
  else
    msg "Re-applying public Git identity: $public_name <$public_email>"
    run_as_target git config --global user.name "$public_name"
    run_as_target git config --global user.email "$public_email"
  fi

  # Claude attribution: disable the co-author trailer.
  local claude_settings="$TARGET_HOME/.claude/settings.json"
  run_as_target mkdir -p "$TARGET_HOME/.claude"
  run_as_target python3 "$scripts_source/installer_config.py" \
    configure-claude-attribution "$claude_settings"

  # Codex attribution: remove deprecated commit_attribution + disable auto git-commit
  # across the primary home and any existing account or provider homes.
  local codex_config="$TARGET_HOME/.codex/config.toml"
  run_as_target mkdir -p "$TARGET_HOME/.codex"
  run_as_target python3 "$scripts_source/installer_config.py" \
    configure-codex-attribution "$codex_config"

  local codex_account_config
  for codex_account_config in "$TARGET_HOME"/.codex-*/config.toml; do
    [ -f "$codex_account_config" ] || continue
    run_as_target python3 "$scripts_source/installer_config.py" \
      configure-codex-attribution "$codex_account_config"
  done

  # Vibe attribution: disable Mistral Vibe commit signature across ~/.vibe
  # and any existing ~/.vibe-* instance homes.
  local vibe_config="$TARGET_HOME/.vibe/config.toml"
  run_as_target mkdir -p "$TARGET_HOME/.vibe"
  run_as_target python3 "$scripts_source/installer_config.py" \
    configure-vibe-attribution "$vibe_config"

  local vibe_instance_config
  for vibe_instance_config in "$TARGET_HOME"/.vibe-*/config.toml; do
    [ -f "$vibe_instance_config" ] || continue
    run_as_target python3 "$scripts_source/installer_config.py" \
      configure-vibe-attribution "$vibe_instance_config"
  done

  # Cursor attribution: only when Cursor's CLI is already configured.
  local cursor_config="$TARGET_HOME/.cursor/cli-config.json"
  if [ -f "$cursor_config" ]; then
    run_as_target python3 "$scripts_source/installer_config.py" \
      configure-cursor-attribution "$cursor_config"
  fi

  install_commit_msg_sanitizer "$scripts_source"
}

# install_commit_msg_sanitizer — Install the global commit-msg sanitizer hook.
#   Copies sanitize_commit_msg.py and a thin commit-msg wrapper into the target
#   user's ~/.git-hooks and points global core.hooksPath there. An existing
#   global core.hooksPath set elsewhere is preserved (the sanitizer must then be
#   installed into that directory manually), so we never silently disable a
#   hooks setup the user already relies on.
#   Args:
#     $1: Directory holding sanitize_commit_msg.py (this repo's scripts/).
install_commit_msg_sanitizer() {
  local scripts_source="$1"
  local hooks_dir="$TARGET_HOME/.git-hooks"
  local current_hooks_path
  current_hooks_path="$(run_as_target git config --global --get core.hooksPath 2>/dev/null || true)"

  if [ -n "$current_hooks_path" ] && [ "$current_hooks_path" != "$hooks_dir" ]; then
    msg "Preserving existing global core.hooksPath ($current_hooks_path); not installing sanitizer there"
    msg "  Install $scripts_source/sanitize_commit_msg.py into that directory's commit-msg hook manually if wanted"
    return 0
  fi

  run_as_target mkdir -p "$hooks_dir"
  run_as_target install -m 0755 "$scripts_source/sanitize_commit_msg.py" "$hooks_dir/sanitize_commit_msg.py"

  run_as_target tee "$hooks_dir/commit-msg" >/dev/null <<'HOOK'
#!/usr/bin/env bash
# commit-msg — Remove AI co-author trailers via the bundled sanitizer.
set -euo pipefail
exec python3 "$(dirname "$0")/sanitize_commit_msg.py" "$1"
HOOK
  run_as_target chmod 0755 "$hooks_dir/commit-msg"

  run_as_target git config --global core.hooksPath "$hooks_dir"
  msg "Installed commit-msg sanitizer hook at $hooks_dir (global core.hooksPath)"
}

# acc_git_hooks_dir — Print the hooks directory this component manages.
#   Args: none. Returns: 0.
acc_git_hooks_dir() { printf '%s\n' "$TARGET_HOME/.git-hooks"; }

# uninstall_git_identity — Remove the global commit-msg sanitizer hook.
#   Only artifacts this component created are removed: the sanitizer script,
#   the commit-msg wrapper, and the global core.hooksPath pointer while it
#   still points at that directory (a hooks path the user redirected elsewhere
#   is left alone). The empty directory is removed only when nothing else lives
#   in it.
#
#   The author identity and the Claude/Codex attribution settings are
#   deliberately NOT reverted: they are the user's own git/agent configuration,
#   and "restoring" them would mean re-enabling AI co-author trailers and
#   private-email attribution that the user never asked for. Deselecting the
#   component therefore means "stop managing my hooks", not "put the leaked
#   attribution back".
#   Args: none. Returns: 0.
uninstall_git_identity() {
  local hooks_dir current
  hooks_dir="$(acc_git_hooks_dir)"
  msg "Removing commit-msg sanitizer hook (author identity is left untouched)"
  current="$(run_as_target git config --global --get core.hooksPath 2>/dev/null || true)"
  if [ "$current" = "$hooks_dir" ]; then
    run_as_target git config --global --unset core.hooksPath || true
    msg "Cleared global core.hooksPath"
  elif [ -n "$current" ]; then
    msg "Leaving foreign global core.hooksPath in place: $current"
  fi
  run_as_target rm -f "$hooks_dir/sanitize_commit_msg.py" "$hooks_dir/commit-msg"
  run_as_target rmdir "$hooks_dir" 2>/dev/null || true
}
