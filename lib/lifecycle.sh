#!/usr/bin/env bash
# lifecycle.sh - Detection and uninstall functions for Agent Command Center
# components. detect_* report live state for --detect; uninstall_* reverse each
# component. Components that wrap a linked repository delegate removal to that
# repository's own --uninstall. git_identity ships no uninstall: clearing a
# user's global Git author identity is destructive and ambiguous, so its [u]
# action only clears the install record (the shared runtime's safe fallback).

ACC_LIFECYCLE_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_uninstall_rate_limit_window_hotkeys >/dev/null 2>&1 \
  || source "$ACC_LIFECYCLE_LIB_DIR/acc_rate_limit_hotkeys.sh"
# shellcheck source=/dev/null
command -v acc_uninstall_window_select_hotkeys >/dev/null 2>&1 \
  || source "$ACC_LIFECYCLE_LIB_DIR/acc_window_select_hotkeys.sh"
# shellcheck source=/dev/null
source "$ACC_LIFECYCLE_LIB_DIR/acc_rust_tools.sh"

# detect_lm_studio - true when the delegated LM Studio app is installed.
detect_lm_studio() { [ -d /opt/lm-studio ]; }

# detect_codex_wrapper - identify the ACC tracking launcher without executing it.
detect_codex_wrapper() {
  [ -f "$TARGET_HOME/.local/bin/codex" ] && grep -q 'codex-agent-tracker' "$TARGET_HOME/.local/bin/codex"
}

# detect_broken_generated_launcher - true when $1 is an unusable generated
# launcher: a regular file that is empty or not parseable as a shell script.
#
# Only this installer writes regular files to these ~/.local/bin paths, so the
# check cannot misread anything the user owns. A component that was deliberately
# uninstalled leaves either nothing or a symlink to the raw binary, and neither
# is a regular file - so a removed wrapper is never mistaken for a corrupt one
# and never resurrected by the callers that use this to decide on a rebuild.
#
# Args: $1 - absolute launcher path.
# Returns: 0 when the launcher exists but cannot run; 1 otherwise.
detect_broken_generated_launcher() {
  local launcher="$1"
  { [ -f "$launcher" ] && [ ! -L "$launcher" ]; } || return 1
  [ -s "$launcher" ] && bash -n "$launcher" 2>/dev/null && return 1
  return 0
}

# detect_qwen3_8_27b_model - report whether LM Studio lists a Qwen4-35B-A3B model.
# Parameters: none.
# Returns: zero when LM Studio lists qwen4-35b-a3b; one otherwise.
detect_qwen3_8_27b_model() {
  printf 'parameters=none\n' >&2
  local status=1
  if command -v lms >/dev/null 2>&1 && run_as_target lms ls 2>/dev/null | grep -qi qwen4-35b-a3b; then
    status=0
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# uninstall_codex_wrapper - restore the raw CLI launcher after removing tracking.
#
# The numbered account launchers (codex1..codex9) only exist to reach the
# tracked wrapper, so they go with it rather than lingering as dead shims.
uninstall_codex_wrapper() {
  run_as_target rm -f "$TARGET_HOME/.local/bin/codex"
  local instance_id
  for instance_id in 1 2 3 4 5 6 7 8 9; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/codex${instance_id}"
  done
  local raw="$TARGET_HOME/.local/share/linux_codex_claude_code_setup/npm/bin/codex"
  [ ! -x "$raw" ] || run_as_target ln -s "$raw" "$TARGET_HOME/.local/bin/codex"
}

# detect_grok_wrapper - identify the ACC tracking launcher without executing it.
detect_grok_wrapper() {
  [ -f "$TARGET_HOME/.local/bin/grok" ] && grep -q 'codex-agent-tracker' "$TARGET_HOME/.local/bin/grok"
}

# uninstall_grok_wrapper - restore the raw Grok binary symlink.
uninstall_grok_wrapper() {
  run_as_target rm -f "$TARGET_HOME/.local/bin/grok"
  local raw="$TARGET_HOME/.grok/bin/grok"
  [ ! -e "$raw" ] || run_as_target ln -s "$raw" "$TARGET_HOME/.local/bin/grok"
}

# detect_qwen_notify_hook - true when the tracked Local Codex launcher is installed.
detect_qwen_notify_hook() { [ -x "$TARGET_HOME/.local/bin/${QWEN_CODEX_LAUNCHER_COMMAND:-qwen-local}" ]; }

# detect_claude_integration - true when the ACC AGENTS.md loader is wired in.
detect_claude_integration() {
  [ -f "$TARGET_HOME/.claude/load-project-agents" ] || [ -f "$TARGET_HOME/.claude/load_project_agents.py" ] || {
    local f="$TARGET_HOME/.claude/settings.json"
    [ -f "$f" ] && grep -q 'load[-_]project[-_]agents' "$f" 2>/dev/null
  }
}

# detect_agent_tracker - true when the tracker config/runtime is installed.
detect_agent_tracker() { [ -d "$TARGET_HOME/.config/codex-agent-tracker" ]; }

# detect_kitty_titles - true when the linked Kitty title CLI is installed.
detect_kitty_titles() { [ -x "$TARGET_HOME/.local/bin/kitty-terminal-description" ]; }

# detect_git_identity - true when this component's work is in place.
#
# The commit-msg sanitizer hook is the only artifact the component owns, so it
# is the primary probe. When the user already runs a foreign global
# core.hooksPath the installer deliberately installs no hook at all, and the
# configured global author identity is then the only observable state, so that
# is used as the fallback signal.
detect_git_identity() {
  local hooks_dir current
  hooks_dir="$(acc_git_hooks_dir)"
  if run_as_target test -f "$hooks_dir/acc-commit-msg" ||
    run_as_target test -f "$hooks_dir/sanitize_commit_msg.py"; then
    return 0
  fi
  current="$(run_as_target git config --global --get core.hooksPath 2>/dev/null || true)"
  if [ -n "$current" ] && [ "$current" != "$hooks_dir" ]; then
    run_as_target git config --global user.email >/dev/null 2>&1
    return
  fi
  return 1
}

# Check both Rust launchers and the notifier beside the resolved reconciler.
# Parameters: none.
# Returns: zero for enabled, runnable speech tools; one otherwise.
detect_tts_announcements() {
  printf 'parameters=none\n' >&2
  local status=1 bin="$TARGET_HOME/.local/bin" reconciler
  if [[ -f "$TARGET_HOME/.config/agent-tts/harness-hooks.enabled" &&
        -f "$bin/agent-tts" && -x "$bin/agent-tts" &&
        -f "$bin/tts-reconcile" && -x "$bin/tts-reconcile" ]] &&
      reconciler="$(readlink -e -- "$bin/tts-reconcile")" &&
      [[ -f "${reconciler%/*}/notify-agent" && -x "${reconciler%/*}/notify-agent" ]]; then
    status=0
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# uninstall_qwen_notify_hook - remove the tracked Local Codex launcher only.
uninstall_qwen_notify_hook() {
  msg "Removing tracked Local Codex launcher"
  run_as_target rm -f "$TARGET_HOME/.local/bin/${QWEN_CODEX_LAUNCHER_COMMAND:-qwen-local}"
  local i
  for i in 1 2 3 4 5 6 7 8 9; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/qwen${i}"
  done
}

# uninstall_claude_integration - remove the ACC AGENTS.md loader and its hook.
uninstall_claude_integration() {
  local claude_dir="$TARGET_HOME/.claude"
  local hook="$claude_dir/load-project-agents"
  msg "Removing ACC Claude AGENTS.md loader and SessionStart hook"
  if [ -f "$claude_dir/settings.json" ]; then
    acc_build_rust_tool acc-installer-config || return 1
    run_as_target "$ACC_RUST_TOOLS_DIR/target/release/acc-installer-config" \
      remove-claude-notifications "$claude_dir/settings.json" "$hook" || return 1
  fi
  run_as_target rm -f "$hook" "$claude_dir/load_project_agents.py" "$claude_dir/acc_logging_utils.py"
}

# uninstall_agent_tracker - stop/disable the tmux user services this component
# owns and drop the env file it generates.
#
# Scope is deliberately limited to component-owned artifacts:
#
#   * The `codex-agent-tracker` binary is NOT removed. It is installed by
#     preinstall_agent_command_center_runtime (the always-on core), and the
#     codex_wrapper, grok_wrapper, qwen/openrouter/nvidia notify-hook wrappers
#     all invoke it at runtime. Those components can remain installed after the
#     tracker service is removed, and because each wrapper guards the call with
#     `[ -x "$tracker" ]`, deleting it silently disabled agent tracking, TTS,
#     and status reporting instead of failing loudly. The framework has no
#     core-uninstall hook, so core assets are retained by design; re-running the
#     installer restores them.
#   * The shared config directory is emptied of this component's `env` file and
#     then removed only when nothing else is left in it, so sibling state does
#     not disappear with the service.
uninstall_agent_tracker() {
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local svc1="${ACC_TRACKER_SERVICE_NAME:-codex-agent-tracker-tmux.service}"
  local svc2="${ACC_SERVICE_NAME:-agent-command-center-tmux.service}"
  local svc3="${ACC_HARNESS_REFRESH_SERVICE_NAME:-acc-harness-refresh.service}"
  msg "Removing Codex agent tracker services"
  run_as_target systemctl --user disable --now "$svc1" 2>/dev/null || true
  run_as_target systemctl --user disable --now "$svc2" 2>/dev/null || true
  run_as_target systemctl --user disable --now "$svc3" 2>/dev/null || true
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/$svc1" \
                      "$TARGET_HOME/.config/systemd/user/$svc2" \
                      "$TARGET_HOME/.config/systemd/user/$svc3"
  run_as_target systemctl --user daemon-reload 2>/dev/null || true
  acc_uninstall_rate_limit_window_hotkeys "$TARGET_HOME/.local/bin"
  acc_uninstall_window_select_hotkeys "$TARGET_HOME/.local/bin"
  run_as_target rm -f "$config_dir/env" "$TARGET_HOME/.config/opencode/plugins/acc-opencode-lifecycle.js" "$TARGET_HOME/.config/opencode/commands/goal.md"
  run_as_target rmdir "$config_dir" 2>/dev/null || true
}

# uninstall_lm_studio - delegate removal to the linked LM Studio repository.
# Parameters: none.
# Returns: the removal command status.
uninstall_lm_studio() {
  printf 'parameters=none\n' >&2
  local status=0
  local dir="${ACC_LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}"
  if [ -f "$dir/install.sh" ]; then
    msg "Delegating LM Studio uninstall to $dir"
    run_as_target bash "$dir/install.sh" --uninstall lm_studio_app,models,serve || true
  else
    msg "LM Studio repository not found; clearing record only"
  fi || status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# uninstall_tts_announcements - delegate removal to the linked TTS repository.
# Parameters: none.
# Returns: zero after disabling the managed hooks, or the linked installer's failure.
uninstall_tts_announcements() {
  printf 'parameters=none\n' >&2
  local dir="${TTS_ANNOUNCEMENTS_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements}"
  local status=0
  # Clear the opt-in first so later account creation cannot recreate these hooks.
  run_as_target rm -f "$TARGET_HOME/.config/agent-tts/harness-hooks.enabled"
  if [ -f "$dir/install.sh" ]; then
    run_as_target bash "$dir/install.sh" --disable-harnesses || status=$?
  else
    msg "TTS announcements repository not found; automatic hooks disabled"
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# uninstall_kitty_titles - delegate removal to the linked Kitty title repository.
# Parameters: none.
# Returns: the removal command status.
uninstall_kitty_titles() {
  printf 'parameters=none\n' >&2
  local status=0
  local dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  if [ -f "$dir/install.sh" ]; then
    msg "Delegating Kitty titles uninstall to $dir"
    run_as_target bash "$dir/install.sh" --uninstall env_file,kitty_remote_control,claude_hook || true
  else
    msg "Kitty title repository not found; clearing record only"
  fi || status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}
