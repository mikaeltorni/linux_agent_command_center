#!/usr/bin/env bash
# desktop_installer.sh — Desktop installer boundary for Agent Command Center.
#
# Components:
#   - install_agent_command_center_components(): Install all command-center
#     desktop integrations used by installation_scripts.
#   - configure_agent_command_center_runtime(): Configure tracker runtime and
#     shell helpers.
#   - refresh_agent_command_center_configs(): Refresh local agent configs in
#     config-only installer mode.
#
# Sourced after installer helpers. Depends on: msg, run_as_target, apt_install,
# need_cmd, log, toml_string_array, and the usual TARGET_* variables.

ACC_DESKTOP_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_DESKTOP_DIR="$(cd "$ACC_DESKTOP_LIB_DIR/.." && pwd)"

# shellcheck source=/dev/null
source "$ACC_DESKTOP_DIR/configs/lmstudio/defaults.sh"
agent_command_center_apply_target_defaults

# shellcheck source=/dev/null
source "$ACC_DESKTOP_LIB_DIR/lm_studio.sh"
# shellcheck source=/dev/null
source "$ACC_DESKTOP_LIB_DIR/qwen_codex.sh"
# shellcheck source=/dev/null
source "$ACC_DESKTOP_LIB_DIR/codex_agent_tracker.sh"

# install_agent_command_center_components — Install local agent desktop pieces.
install_agent_command_center_components() {
  configure_lm_studio_local_agents
  install_lm_studio
  install_qwen_codex_cli
  install_codex_cli
  install_codex_notify_hook
  install_shared_codex_skills
}

# configure_agent_command_center_runtime — Configure tracker runtime services.
configure_agent_command_center_runtime() {
  configure_codex_agent_tracker
}

# refresh_codex_config — Regenerate ~/.codex/config.toml from current defaults.
refresh_codex_config() {
  msg "Regenerating ~/.codex/config.toml from current defaults..."

  local codex_status_line
  codex_status_line="$(toml_string_array CODEX_STATUS_LINE)"
  run_as_target env \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_STATUS_LINE_TOML="$codex_status_line" \
    python3 "$ACC_DESKTOP_DIR/scripts/update_codex_config.py"

  msg "Codex config.toml regenerated."
}

# refresh_agent_command_center_configs — Refresh local-agent generated configs.
refresh_agent_command_center_configs() {
  configure_lm_studio_local_agents
  regenerate_qwen_config_toml
  regenerate_qwen_model_catalog
  refresh_codex_config
}
