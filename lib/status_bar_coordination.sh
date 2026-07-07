#!/usr/bin/env bash
# status_bar_coordination.sh — Keep ACC-owned Codex homes aligned with
# claude_code_status_bar field selections (ca / qa launchers).

# _acc_status_bar_selection_toml AGENT — Print a TOML status_line array from the
# shared field-selection file when the status-bar repository is available.
_acc_status_bar_selection_toml() {
  local agent="$1"
  local status_bar_dir="${CLAUDE_CODE_STATUS_BAR_DIR:-$TARGET_HOME/projects/claude_code_status_bar}"
  local helper="$status_bar_dir/agent_field_selection.py"
  [[ -f "$helper" ]] || return 1
  python3 "$helper" toml-array "$agent" "$TARGET_HOME"
}

# acc_reapply_status_bar_tui_configs — Re-apply codex_tui, qwen_tui,
# openrouter_tui, and nvidia_tui after ACC refreshes that rewrite
# ~/.codex-qwen/config.toml (qa), ~/.codex-openrouter/config.toml (oa),
# ~/.codex-nvidia/config.toml (na), or create ~/.codex-api (ca).
acc_reapply_status_bar_tui_configs() {
  local status_bar_dir="${CLAUDE_CODE_STATUS_BAR_DIR:-$TARGET_HOME/projects/claude_code_status_bar}"
  [[ -f "$status_bar_dir/install.sh" ]] || return 0
  msg "Re-applying claude_code_status_bar selections for ca/qa/oa/na launchers"
  env TARGET_HOME="$TARGET_HOME" TARGET_USER="$TARGET_USER" \
    bash "$status_bar_dir/install.sh" --select codex_tui,qwen_tui,openrouter_tui,nvidia_tui || {
      msg "WARN: status-bar re-apply failed (non-fatal)"
      return 0
    }
}