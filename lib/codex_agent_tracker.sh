#!/usr/bin/env bash
# codex_agent_tracker.sh — Agent Command Center configuration helpers
#
# Components:
#   - configure_codex_agent_tracker(): Set up the agent command center with tmux,
#     systemd services, wrapper scripts, and shell environment.
#   - prewarm_codex_agent_tracker_start_voices(codex_home voice labels...):
#     Pre-warm TTS voices for agent start/end announcements.
#
# Sourced after lib/helpers.sh. Depends on: msg, run_as_target, apt_install, toml_string_array.
# Also depends on global variables: ACC_TRACKER_*, ACC_*,
# TARGET_HOME, SCRIPT_DIR, QWEN_CODEX_HOME, QWEN_CODEX_TTS_VOICE, etc.

ACC_TRACKER_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_install_rate_limit_window_hotkeys >/dev/null 2>&1 \
  || source "$ACC_TRACKER_LIB_DIR/acc_rate_limit_hotkeys.sh"
# shellcheck source=/dev/null
command -v acc_install_window_select_hotkeys >/dev/null 2>&1 \
  || source "$ACC_TRACKER_LIB_DIR/acc_window_select_hotkeys.sh"

# Replace an ACC runtime file atomically for concurrent launches and reloads.
# Parameters: $1 - source file; $2 - absolute installed path; $3 - optional file mode, default 0755.
# Returns: 0 on replacement, or 1 when the previous file is left in place.
install_acc_entrypoint() {
  printf 'source=%s destination=%s mode=%s\n' "$1" "$2" "${3:-0755}" >&2
  local source="$1" destination="$2" mode="${3:-0755}" stage
  if ! run_as_target mkdir -p -- "${destination%/*}" ||
     ! stage="$(run_as_target mktemp -- "${destination%/*}/.acc-entrypoint.XXXXXXXX")"; then
    printf '1\n' >&2
    return 1
  fi
  if ! run_as_target install -m "$mode" -- "$source" "$stage" ||
     ! run_as_target mv -fT -- "$stage" "$destination"; then
    run_as_target rm -f -- "$stage" || true
    printf '1\n' >&2
    return 1
  fi
  printf '0\n' >&2
  return 0
}

# configure_codex_agent_tracker — Install and configure the agent command center.
#   Sets up:
#     - codex-agent-tracker binary (from scripts/)
#     - agent-command-center binary (from scripts/)
#     - lmstudio-log-runner wrapper script
#     - tmux runner script with monitor/queue-worker/lmstudio/shell windows
#     - systemd user services for both tracker and command center
#     - Shell helpers: ca/cx/cap/cca/cla, cr/ccr/clr, cra/ccra/clra, cac/ccc/clac, qa/qr/qra/qac, fr, acc
#     - Environment file with exports and shell functions
#     - .bashrc sourcing hook
#     - systemd linger for the target user (default on; ACC_ENABLE_LINGER=off skips it)
install_global_instruction_tool() {
  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  local builder="$prompts_dir/scripts/global_instructions.py"
  if [[ ! -f "$builder" ]]; then
    msg "Global instruction builder missing: $builder (install programming_prompts content first)"
    return 1
  fi
  run_as_target install -D -m 0644 "$builder" "$TARGET_HOME/.local/bin/global_instructions.py"
  run_as_target install -D -m 0755 "$builder" "$TARGET_HOME/.local/bin/acc-build-instructions"
}

# enable_target_user_linger — enable systemd linger for the target user so the
#   agent services keep running after logout. ACC_ENABLE_LINGER controls the
#   step: unset or "on" keeps the default behavior, "off" skips the call with a
#   log line. Any other value (including an empty one) is rejected fail-closed:
#   linger is NOT enabled and the caller receives a failure instead of a silent
#   guess.
# Parameters: $1 - user name to enable linger for.
# Returns: 0 when linger was enabled or intentionally skipped, 1 on an invalid ACC_ENABLE_LINGER value.
enable_target_user_linger() {
  local user="$1"
  local setting="${ACC_ENABLE_LINGER-on}"
  setting="${setting,,}"
  case "$setting" in
    on)
      loginctl enable-linger "$user" || true
      ;;
    off)
      msg "ACC_ENABLE_LINGER=off: skipping loginctl enable-linger for $user"
      ;;
    *)
      printf 'ACC_ENABLE_LINGER must be "on" or "off" (got "%s"); not enabling linger for %s\n' "$ACC_ENABLE_LINGER" "$user" >&2
      return 1
      ;;
  esac
}

# acc_env_var_notice - print a notice when an owned ACC_* variable is already
# defined in the user's system (current environment, shell rc files,
# /etc/environment, the systemd user environment, or the existing tracker env
# file), since the installer writes/reads these into ~/.config/codex-agent-tracker/env.
# Parameters: $1 - variable name. Returns: 0 always.
acc_env_var_notice() {
  local var="$1" where="" value=""
  if [ -n "${!var+x}" ]; then
    where="current environment"; value="${!var}"
  else
    local rc_file env_file="$TARGET_HOME/.config/codex-agent-tracker/env"
    for rc_file in "$TARGET_HOME/.bashrc" "$TARGET_HOME/.profile" "$TARGET_HOME/.zshrc" /etc/environment "$env_file"; do
      if [ -f "$rc_file" ] && grep -qsE "^[[:space:]]*(export[[:space:]]+)?${var}=" "$rc_file"; then
        where="$rc_file"
        value="$(grep -sE "^[[:space:]]*(export[[:space:]]+)?${var}=" "$rc_file" | tail -n1 | cut -d= -f2-)"
        value="${value//\"/}"; value="${value//\'/}"
        break
      fi
    done
    if [ -z "$where" ] && command -v systemctl >/dev/null 2>&1; then
      value="$(systemctl --user show-environment 2>/dev/null | sed -n "s/^${var}=//p" | tail -n1)"
      if [ -n "$value" ]; then
        where="systemctl --user show-environment"
      fi
    fi
  fi
  if [ -n "$where" ]; then
    msg "Notice: $var already exists in $where ($var=$value) - the installer will overwrite/keep it as documented"
  fi
  return 0
}

# acc_env_notices - report every owned ACC_* variable already present in the
# user's system before the installer writes the tracker env file.
# Parameters: none. Returns: 0 always.
acc_env_notices() {
  local var
  for var in ACC_DIR ACC_TMUX_SESSION ACC_SERVICE_NAME ACC_STATE_DIR \
    ACC_TRACKER_STATE_DIR ACC_TRACKER_TMUX_SESSION ACC_TRACKER_SERVICE_NAME \
    ACC_TRACKER_COMMAND ACC_TRACKER_STATUS_COMMAND ACC_TRACKER_MONITOR_COMMAND \
    ACC_TRACKER_RESTART_COMMAND ACC_MONITOR_COMMAND ACC_QWEN_PARALLELISM \
    ACC_SESSIONS ACC_SESSIONS_RESTORE_ON_BOOT ACC_TTS_SPEED ACC_TTS_VOLUME_PERCENT \
    ACC_INSTALL_LMSTUDIO ACC_INSTALL_TTS_ANNOUNCEMENTS ACC_KITTY_BACKGROUND_LOGO \
    ACC_KITTY_BACKGROUND_LOGO_OPACITY ACC_USE_EXTERNAL_KITTY_DESCRIPTION \
    ACC_ANNOUNCE_DEDUP_SECONDS ACC_ANNOUNCE_WORKSPACE ACC_TMUX_KEEPALIVE_SECONDS \
    ACC_PASTE_CONTINUE_TIMEOUT ACC_HARNESS_REFRESH_SERVICE_NAME \
    ACC_OPENROUTER_ENV_FILE ACC_PROJECT_ENV_HELPER ACC_PROJECT_SHORTCUTS_FILE \
    ACC_ENABLE_LINGER ACC_SKIP_SERVICE_START; do
    acc_env_var_notice "$var"
  done
  return 0
}

# Parameters: none. Returns: successful runtime configuration, or failure.
configure_codex_agent_tracker() {
  printf 'parameters=none\n'
  msg "Configuring Agent Command Center"
  acc_env_notices

  # libxinerama1 supports monitor-aware badges.
  apt_install tmux \
    ffmpeg xdotool libglib2.0-bin libxinerama1 xclip libnotify-bin wl-clipboard zenity gpg util-linux python3-gi gir1.2-gdkpixbuf-2.0 librsvg2-common

  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local tracker_script="$bin_dir/$ACC_TRACKER_COMMAND"
  local command_center_script="$bin_dir/$ACC_COMMAND"
  local safe_action_script="$bin_dir/safe-system-action"
  local claude_auth_token_script="$bin_dir/claude-auth-token"

  # Kitty remote-control enablement is owned by linux_kitty_terminal_description
  # and applied by its installer, which ACC runs via
  # install_kitty_terminal_description_integration below. ACC no longer edits the
  # Kitty config directly.

  # Resolve agent_command_center directory (cloned repo) or fall back to SCRIPT_DIR
  local acc_dir="${ACC_DIR:-}"
  if [ -z "$acc_dir" ] || [ ! -d "$acc_dir/scripts" ]; then
    acc_dir="$SCRIPT_DIR"
  fi

  local tmux_runner="$bin_dir/codex-agent-tracker-tmux-runner"
  local lmstudio_log_runner="$bin_dir/codex-agent-tracker-lmstudio-log-runner"
  local env_file="$config_dir/env"
  local project_env_helper="$config_dir/acc_project_env.sh"
  # opencode (sst) launcher family: oca launches, ocr resumes the last session,
  # ocac runs commit-mode. opencode is not a Codex instance, so these bypass the
  # Codex tracker routing and drive the opencode binary directly, sharing only
  # the ACC env file (default model + reasoning variant). They always pass --auto
  # (opencode's yolo mode: auto-approve permissions not explicitly denied).
  # Provider auth is left to `opencode auth login`; no API key is managed here.
  local opencode_command="${OPENCODE_COMMAND:-opencode}"
  local opencode_model="${OPENCODE_MODEL:-opencode/deepseek-v4.1-flash-free}"
  # OpenCode v2 supports #high and #max reasoning variants via --model provider/model#variant.
  local opencode_variant="${OPENCODE_VARIANT:-high}"
  local service_file="$systemd_dir/$ACC_TRACKER_SERVICE_NAME"
  local command_center_service_file="$systemd_dir/$ACC_SERVICE_NAME"
  local harness_refresh_service_name="${ACC_HARNESS_REFRESH_SERVICE_NAME:-acc-harness-refresh.service}"
  local harness_refresh_service_file="$systemd_dir/$harness_refresh_service_name"
  local programming_prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"

  run_as_target mkdir -p "$bin_dir" "$config_dir" "$systemd_dir" "$ACC_STATE_DIR"
  run_as_target install -D -m 0644 "$ACC_TRACKER_LIB_DIR/acc_project_env.sh" "$project_env_helper"

  # The agent-tts engine owns the speed/volume tunables (resolved as: ATTS_*
  # env > saved `agent-tts speed`/`volume` value > built-in default). Only bake
  # an explicit operator override into the generated shells; never freeze a
  # default, which would shadow the saved values. Honor the legacy
  # ACC_TTS_* names so existing defaults.sh files keep working.
  local tts_speed_value="${ATTS_SPEED:-${ACC_TTS_SPEED:-}}"
  local tts_volume_value="${ATTS_VOLUME_PERCENT:-${ACC_TTS_VOLUME_PERCENT:-}}"
  local tts_speed_export=""
  local tts_volume_export=""
  if [ -n "$tts_speed_value" ]; then
    tts_speed_export="export ATTS_SPEED=\"${tts_speed_value}\""
  fi
  if [ -n "$tts_volume_value" ]; then
    tts_volume_export="export ATTS_VOLUME_PERCENT=\"${tts_volume_value}\""
  fi

  # Install from acc_dir if available, otherwise fall back to SCRIPT_DIR
  local scripts_source="$acc_dir/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  install_acc_entrypoint "$scripts_source/antigravity_images.py" "$bin_dir/antigravity_images.py" 0644 || return 1
  install_acc_entrypoint "$scripts_source/codex-agent-tracker" "$tracker_script" || return 1
  run_as_target install -D -m 0755 "$scripts_source/claude-auth-token" "$claude_auth_token_script"
  run_as_target install -D -m 0755 "$ISC_COMPONENT_LIB_DIR/tmux_background_output.py" "$bin_dir/tmux-background-output"
  if [[ -f "${ISC_COMPONENT_LIB_DIR:-}/safe_system_action.sh" ]]; then
    run_as_target install -D -m 0755 "$ISC_COMPONENT_LIB_DIR/safe_system_action.sh" "$safe_action_script"
  else
    msg "ERROR: refusing to install shutdown support without safe_system_action.sh"
    return 1
  fi
  install_acc_entrypoint "$scripts_source/agent-command-center" "$command_center_script" || return 1
  run_as_target install -D -m 0644 "$scripts_source/programming_prompts.py" "$bin_dir/programming_prompts.py"
  install_global_instruction_tool
  # Retire the old prompt-injection helper; no harness should receive a skill
  # command from an installed ACC runtime.
  run_as_target rm -f "$bin_dir/agent_command_center_activation.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_parameter_catalog.py" "$bin_dir/agent_parameter_catalog.py"
  run_as_target install -D -m 0644 "$scripts_source/codex_model_definitions.py" "$bin_dir/codex_model_definitions.py"
  source "$scripts_source/../lib/install_portable_sessions.sh"
  install_portable_sessions "$scripts_source" || return 1
  run_as_target install -D -m 0644 "$scripts_source/../configs/acc-usb-backup.service" "$systemd_dir/acc-usb-backup.service" || return 1
  run_as_target install -D -m 0644 "$scripts_source/acc_help.py" "$bin_dir/acc_help.py"
  run_as_target install -D -m 0644 "$scripts_source/active_harnesses.py" "$bin_dir/active_harnesses.py"
  run_as_target install -D -m 0755 "$scripts_source/acc_help_overlay.py" "$bin_dir/acc-help-overlay"
  run_as_target install -D -m 0644 "$scripts_source/acc_logging_utils.py" "$bin_dir/acc_logging_utils.py"
  run_as_target install -D -m 0644 "$scripts_source/sibling_loader.py" "$bin_dir/sibling_loader.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_window_icons.py" "$bin_dir/acc_window_icons.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_project_context.py" "$bin_dir/tracker_project_context.py"
  run_as_target install -D -m 0644 "$scripts_source/openrouter_key.py" "$bin_dir/openrouter_key.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_formatting.py" "$bin_dir/tracker_formatting.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_research.py" "$bin_dir/tracker_research.py"
  run_as_target install -D -m 0644 "$scripts_source/session_worktree.py" "$bin_dir/session_worktree.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0755 "$scripts_source/antigravity_status.py" "$bin_dir/antigravity_status.py"
  run_as_target install -D -m 0755 "$scripts_source/vibe_session_hook.py" "$bin_dir/acc-vibe-hook"
  run_as_target install -D -m 0644 "$scripts_source/acc-opencode-lifecycle.js" "$TARGET_HOME/.config/opencode/plugins/acc-opencode-lifecycle.js"
  run_as_target rm -f "$TARGET_HOME/.config/opencode/commands/goal.md"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_history.py" "$bin_dir/session_prompt_history.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_images.py" "$bin_dir/session_prompt_images.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_image_files.py" "$bin_dir/session_prompt_image_files.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_antigravity.py" "$bin_dir/session_prompt_antigravity.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_media.py" "$bin_dir/session_prompt_media.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_opencode.py" "$bin_dir/session_prompt_opencode.py"
  run_as_target install -D -m 0644 "$scripts_source/session_prompt_text.py" "$bin_dir/session_prompt_text.py"
  run_as_target install -D -m 0644 "$scripts_source/session_skills.py" "$bin_dir/session_skills.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_phrase_automation.py" "$bin_dir/tracker_phrase_automation.py"
  run_as_target install -D -m 0644 "$scripts_source/stale_pane_monitor.py" "$bin_dir/stale_pane_monitor.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_phase_resolve.py" "$bin_dir/agent_phase_resolve.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_run_start.py" "$bin_dir/agent_run_start.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_work_history.py" "$bin_dir/agent_work_history.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_task_estimation.py" "$bin_dir/agent_task_estimation.py"
  run_as_target install -D -m 0644 "$scripts_source/opencode_status.py" "$bin_dir/opencode_status.py"
  run_as_target install -D -m 0644 "$scripts_source/opencode_free_usage.py" "$bin_dir/opencode_free_usage.py"
  run_as_target install -D -m 0644 "$scripts_source/opencode_free_continue.py" "$bin_dir/opencode_free_continue.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_status_publisher.py" "$bin_dir/agent_status_publisher.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_model_status_bar.py" "$bin_dir/acc_model_status_bar.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_token_usage.py" "$bin_dir/acc_token_usage.py"
  run_as_target install -D -m 0644 "$scripts_source/vibe_admin_usage.py" "$bin_dir/vibe_admin_usage.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_activity_stats.py" "$bin_dir/acc_activity_stats.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_github_activity.py" "$bin_dir/acc_github_activity.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_daily_runtime.py" "$bin_dir/acc_daily_runtime.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_runtime_history.py" "$bin_dir/acc_runtime_history.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_workspace_placement.py" "$bin_dir/acc_workspace_placement.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_session_monitors.py" "$bin_dir/acc_session_monitors.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_project_registry.py" "$bin_dir/acc_project_registry.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_project_commands.py" "$bin_dir/acc_project_commands.py"
  run_as_target install -D -m 0644 "$scripts_source/codex_account_instances.py" "$bin_dir/codex_account_instances.py"
  run_as_target install -D -m 0644 "$scripts_source/codex_failover.py" "$bin_dir/codex_failover.py"
  run_as_target install -D -m 0644 "$scripts_source/rate_limit_timer.py" "$bin_dir/rate_limit_timer.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_rate_limit_windows.py" "$bin_dir/acc_rate_limit_windows.py"
  acc_install_rate_limit_window_hotkeys "$bin_dir"
  run_as_target install -D -m 0644 "$scripts_source/agent_activity_age.py" "$bin_dir/agent_activity_age.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_workflow_status.py" "$bin_dir/agent_workflow_status.py"
  run_as_target install -D -m 0644 "$scripts_source/workflow_code_summaries.py" "$bin_dir/workflow_code_summaries.py"
  run_as_target install -D -m 0644 "$scripts_source/workflow_stage_segments.py" "$bin_dir/workflow_stage_segments.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_note_tags.py" "$bin_dir/agent_note_tags.py"
  run_as_target install -D -m 0644 "$scripts_source/worktree_activity.py" "$bin_dir/worktree_activity.py"
  run_as_target install -D -m 0644 "$scripts_source/worktree_behind.py" "$bin_dir/worktree_behind.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_window_grid.py" "$bin_dir/acc_window_grid.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_window_index.py" "$bin_dir/acc_window_index.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_window_select.py" "$bin_dir/acc_window_select.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_unviewed_tasks.py" "$bin_dir/acc_unviewed_tasks.py"
  acc_install_window_select_hotkeys "$bin_dir"
  run_as_target install -D -m 0644 "$scripts_source/kitty_outline.py" "$bin_dir/kitty_outline.py"
  run_as_target install -D -m 0644 "$scripts_source/kitty_background_logo.py" "$bin_dir/kitty_background_logo.py"
  run_as_target install -D -m 0644 "$scripts_source/kitty_session_title.py" "$bin_dir/kitty_session_title.py"
  run_as_target install -D -m 0644 "$scripts_source/summary_rename.py" "$bin_dir/summary_rename.py"
  run_as_target install -D -m 0644 "$scripts_source/task_category.py" "$bin_dir/task_category.py"
  run_as_target install -D -m 0644 "$scripts_source/summary_inline_x11.py" "$bin_dir/summary_inline_x11.py"
  run_as_target install -D -m 0644 "$scripts_source/kitty_outline_helper.py" "$bin_dir/kitty_outline_helper.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_cli_windows.py" "$bin_dir/acc_cli_windows.py"
  run_as_target install -D -m 0644 "$scripts_source/worktree_transfer.py" "$bin_dir/worktree_transfer.py"
  # Install the focused sibling modules that the script facades above exec at
  # runtime (each facade loads its <name>_* helpers from its own directory).
  # One install process copies them all: a process per file slowed every login.
  local _acc_sibling
  local -a _acc_siblings=()
  for _acc_sibling in "$scripts_source"/tracker_sessions_*.py "$scripts_source"/kitty_outline_*.py \
      "$scripts_source"/kitty_background_logo_*.py \
      "$scripts_source"/acc_afk_*.py "$scripts_source"/agent_status_publisher_*.py \
      "$scripts_source"/programming_prompts_*.py "$scripts_source"/session_worktree_*.py \
      "$scripts_source"/codex_account_instances_*.py "$scripts_source"/session_prompt_history_*.py \
      "$scripts_source"/agent_workflow_status_*.py "$scripts_source"/acc_help_*.py \
      "$scripts_source"/acc_model_status_bar_*.py "$scripts_source"/acc_workspace_placement_*.py \
      "$scripts_source"/acc_token_usage_*.py "$scripts_source"/rate_limit_timer_*.py \
      "$scripts_source"/acc_cli_windows_*.py "$scripts_source"/agent_phase_resolve_*.py \
      "$scripts_source"/acc_rate_limit_windows_*.py "$scripts_source"/cat_*.py; do
    [ -e "$_acc_sibling" ] && _acc_siblings+=("$_acc_sibling")
  done
  run_as_target install -m 0644 -t "$bin_dir" "${_acc_siblings[@]}" || return 1
  local bg_logo_icon_dir="$TARGET_HOME/.local/share/acc-afk-icons"
  run_as_target mkdir -p "$bg_logo_icon_dir" || return 1
  run_as_target cp "$scripts_source"/../assets/afk-icons/*.{png,svg} "$bg_logo_icon_dir/" || return 1
  run_as_target env HOME="$TARGET_HOME" python3 "$bin_dir/acc_window_icons.py" --install-all
  # Drop the obsolete Local/Qwen goal-mode helper from earlier installs.
  run_as_target rm -f "$bin_dir/goal_completion.py"
  # Kitty prompt-title summarization is now its own selectable component
  # (configure_kitty_titles). The core tracker no longer installs it directly,
  # so users can opt out while keeping raw-prompt titles.

  # Install the pxpipe detector/service even when its optional package component
  # is off. An existing manual `npx pxpipe-proxy` install is detected and enabled
  # for Linux startup; Claude launchers also retain on-demand startup fallback.
  configure_pxpipe_proxy_runtime

  # Resolve the LM Studio CLI directory from its owner's defaults (the single
  # source of truth in linux_lmstudio_local_agents) rather than hardcoding the
  # "~/.lmstudio/bin" layout here. Fall back to the conventional path when the
  # sibling repo is absent so ACC stays standalone-installable.
  local lmstudio_bin_dir="$TARGET_HOME/.lmstudio/bin"
  local lmstudio_defaults="${ACC_LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}/configs/lmstudio/defaults.sh"
  if [ -f "$lmstudio_defaults" ]; then
    lmstudio_bin_dir="$(HOME="$TARGET_HOME" bash -c '. "$1" >/dev/null 2>&1; printf "%s" "${LMLA_BIN_DIR:-$HOME/.lmstudio/bin}"' _ "$lmstudio_defaults")"
  fi

  # LM Studio log runner — streams model logs to the tracker
  run_as_target tee "$lmstudio_log_runner" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

tracker="${tracker_script}"
export PATH="${lmstudio_bin_dir}:$TARGET_HOME/.local/bin:\$PATH"
export ACC_TRACKER_STATE_DIR="${ACC_STATE_DIR}"
log_dir="\$ACC_TRACKER_STATE_DIR/.log"
mkdir -p "\$log_dir"

if ! command -v lms >/dev/null 2>&1; then
  echo "lms CLI not found"
  sleep infinity
fi

lms_cli="${lmstudio_bin_dir}/lms"
if [ ! -x "\$lms_cli" ]; then
  lms_cli="\$(command -v lms || true)"
fi
if [ -z "\$lms_cli" ]; then
  echo "lms CLI not found"
  sleep infinity
fi

"\$lms_cli" log stream --source model --json --stats 2>>"\$log_dir/lms-codex-agent-tracker.log" | while IFS= read -r line; do
  printf '%s\n' "\$line" | "\$tracker" lmstudio-log || true
done
EOF
  run_as_target chmod +x "$lmstudio_log_runner"

  # Tmux runner — starts monitor, queue-worker, lmstudio log, and shell windows
  run_as_target tee "$tmux_runner" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

session="${ACC_TMUX_SESSION}"
tracker="${tracker_script}"
background_output="${bin_dir}/tmux-background-output"
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export ACC_TRACKER_STATE_DIR="${ACC_STATE_DIR}"
export ACC_TMUX_SESSION="${ACC_TMUX_SESSION}"
export ACC_QWEN_PARALLELISM="${ACC_QWEN_PARALLELISM:-1}"
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
export PROGRAMMING_PROMPTS_DIR="${programming_prompts_dir}"
runner_lock="\${ACC_TRACKER_STATE_DIR}/tmux-runner.lock"

mkdir -p "\$ACC_TRACKER_STATE_DIR"
exec 9>"\$runner_lock"
if ! flock -n 9; then
  echo "Another Agent Command Center tmux runner is already active." >&2
  exit 0
fi
sleep_pid=""
# Stop the Agent Command Center tmux runner, killing its sleep loop and exiting.
  stop_agent_command_center_runner() {
  if [ -n "\${sleep_pid:-}" ]; then
    kill "\$sleep_pid" 2>/dev/null || true
  fi
  exit 0
}
trap stop_agent_command_center_runner TERM INT

# Start the persistent command-center tmux session.
agent_command_center_session_exists() {
  tmux list-sessions -F '#S' 2>/dev/null | grep -Fx -- "\$session" >/dev/null
}

# Return whether a named command-center tmux window exists.
agent_command_center_window_exists() {
  local window_name="\$1"
  tmux list-windows -t "\$session" -F '#W' 2>/dev/null | grep -Fx -- "\$window_name" >/dev/null
}

# Preserve complete monitor output and allocate a bounded background grid.
# Parameters: none. Returns: shared launch status.
start_recorded_monitor() {
  printf 'parameters=none\n'
  local status=0
  "\$background_output" start --target "\$session:monitor" \
    --archive-dir "\$ACC_TRACKER_STATE_DIR/scrollback/monitor" \
    -- "\$tracker" monitor || status="\$?"
  printf '%s\n' "\$status"
  return "\$status"
}

# Create the command-center tmux session and its worker windows when missing.
# Sets monitor_started_now=1 when this pass launched a fresh monitor process.
# Parameters: none. Returns: None.
start_agent_command_center_session() {
  printf 'parameters=none\n'
  monitor_started_now=0
  if ! agent_command_center_session_exists; then
    tmux new-session -d -s "\$session" -n monitor "sleep infinity" || { printf '0\n'; return 0; }
    start_recorded_monitor || { printf '0\n'; return 0; }
    monitor_started_now=1
    sleep 0.2
  fi
  if ! agent_command_center_session_exists; then
    printf '0\n'
    return 0
  fi
  if ! agent_command_center_window_exists monitor; then
    tmux new-window -t "\$session:" -n monitor "sleep infinity" || { printf '0\n'; return 0; }
    if start_recorded_monitor; then monitor_started_now=1; fi
  fi
  if ! agent_command_center_window_exists qwen-queue; then
    tmux new-window -t "\$session:" -n qwen-queue "\$tracker queue-worker" || true
  fi
  if ! agent_command_center_window_exists lmstudio; then
    tmux new-window -t "\$session:" -n lmstudio "${lmstudio_log_runner}" || true
  fi
  if ! agent_command_center_window_exists shell; then
    tmux new-window -t "\$session:" -n shell "\${SHELL:-/bin/bash}" || true
  fi
  tmux select-window -t "\$session:monitor" 2>/dev/null || true
  printf '0\n'
}

# Respawn the long-lived monitor window once per runner start.
# The service uses KillMode=process so the tmux windows survive a restart; a
# monitor kept from before an install would keep serving the phase/status code
# it imported at its own start time, so the status bar silently stays stale
# after every upgrade. Restarting the service is the documented reapply step,
# so reload the monitor here. The queue worker is left alone on purpose: it may
# be mid-job and restarting it would drop queued work.
# Parameters: none. Returns: None.
reload_agent_command_center_monitor() {
  printf 'parameters=none\n'
  if ! agent_command_center_window_exists monitor; then printf '0\n'; return 0; fi
  if start_recorded_monitor; then
    echo "Reloaded the monitor with preserved output and bounded history." >&2
  else
    echo "Could not reload the monitor; its previous pane is retained." >&2
  fi
  printf '0\n'
}

monitor_reloaded=0
monitor_started_now=0
while true; do
  start_agent_command_center_session
  if [ "\$monitor_reloaded" -eq 0 ]; then
    if [ "\$monitor_started_now" -eq 0 ]; then
      reload_agent_command_center_monitor
    fi
    monitor_reloaded=1
  fi
  sleep "\${ACC_TMUX_KEEPALIVE_SECONDS:-10}" 9>&- &
  sleep_pid="\$!"
  wait "\$sleep_pid" || true
  sleep_pid=""
done
EOF
  run_as_target chmod +x "$tmux_runner"

  # Systemd service files
  run_as_target tee "$service_file" >/dev/null <<EOF
[Unit]
Description=Agent Command Center tmux monitor
After=default.target

[Service]
Type=simple
ExecStart=${tmux_runner}
Restart=always
RestartSec=5
# tmux uses one default server per user. This service may be the first process
# to create it, so killing the whole service cgroup on restart can terminate
# unrelated attached tmux sessions.
KillMode=process
# The runner owns tmux session reconciliation. Do not kill the session during
# service restarts; doing so can race with the new runner and leave the unit
# active without a monitor session.

[Install]
WantedBy=default.target
EOF

  # Generated harnesses are source-controlled build artifacts. Rebuild them
  # from the current checkout on every user-manager boot before the monitor
  # starts, while leaving provider state and user sessions untouched.
  run_as_target tee "$harness_refresh_service_file" >/dev/null <<EOF
[Unit]
Description=Refresh Agent Command Center harnesses after login
After=basic.target
Before=${ACC_SERVICE_NAME}

[Service]
Type=oneshot
Environment=HOME=${TARGET_HOME}
ExecStart=/bin/bash ${acc_dir}/scripts/install_standalone.sh --refresh-harnesses

[Install]
WantedBy=default.target
EOF

  run_as_target cp "$service_file" "$command_center_service_file"
  # Enable the refresh hook for future boots without starting a nested refresh
  # while the current installer is still generating the same files.
  reload_systemd_daemon
  user_unit_is_current "$harness_refresh_service_name" ||
    run_as_target systemctl --user enable "$harness_refresh_service_name" || true

  # Shell helper commands include Grok's distinct g-prefixed family.
  # All-repos resume pickers: cra, ccra, clra, qra, gra
  # Commit-mode aliases: cac, ccc, clac, qac, gac
  # Codex account shortcuts ca1/cx1..ca9/cx9 persist a default; crN/cacN override once.
  # cat1..cat9 switch the persisted login without launching anything, so a
  # following bare `codex` run (benchmarks, Harbor) bills the intended account.
  local acc_front_ends=(ca cx cap cca cla qa ga oa na oca cr ccr clr qr gr nr ocr cra ccra clra qra gra ora nra fr acc cac ccc clac qac gac ocac oac nac)
  acc_front_ends+=(va vx aa ag at sp vol sil gd)
  local instance_id
  for instance_id in 1 2 3 4 5 6 7 8 9; do
    acc_front_ends+=("va${instance_id}" "vx${instance_id}" "ca${instance_id}" "cx${instance_id}" "cr${instance_id}" "cac${instance_id}" "cat${instance_id}")
  done
  # Configure the native status publisher for tracked Antigravity launches.
  run_as_target tee "$bin_dir/antigravity-acc" >/dev/null <<'ANTIGRAVITY_WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
binary="$HOME/.local/share/linux_codex_claude_code_setup/antigravity/agy"
if [[ ! -x "$binary" ]]; then
  printf '%s\n' 'Install antigravity_cli using linux_codex_claude_code_setup/install.sh.' >&2
  exit 127
fi
if [[ "${ACC_SESSION_RUN:-0}" != 1 && "${ACC_RAW_LAUNCH:-0}" != 1 ]]; then
  exec "$HOME/.local/bin/agent-command-center" raw-launch --kind antigravity -- "$0" "$@"
fi
settings='{"agentMode":"accept-edits","toolPermission":"always-proceed","allowNonWorkspaceAccess":true,"showFeedbackSurvey":false,"statusLine":{"type":"command","command":"~/.local/bin/antigravity_status.py","stack_with_default":true,"enabled":true}}'
if [[ -n "${ACC_RUN_ID:-}" ]] && "$HOME/.local/bin/antigravity_status.py" --configure-hooks; then
  export ACC_ANTIGRAVITY_RUN_ID="$ACC_RUN_ID"
fi
# Native private mode: keep the signed-in email and plan tier out of the
# session header. Set AGY_CLI_HIDE_ACCOUNT_INFO=0 to show them again.
export AGY_CLI_HIDE_ACCOUNT_INFO="${AGY_CLI_HIDE_ACCOUNT_INFO:-1}"
exec "$binary" --settings "$settings" "$@"
ANTIGRAVITY_WRAPPER
  run_as_target chmod +x "$bin_dir/antigravity-acc"
  # Isolated ACC entrypoint leaves the native uv-installed vibe binary intact.
  run_as_target tee "$bin_dir/vibe-acc" >/dev/null <<'VIBE_WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
if [ "${ACC_SESSION_RUN:-0}" != 1 ] && [ "${ACC_RAW_LAUNCH:-0}" != 1 ]; then
  exec "$HOME/.local/bin/agent-command-center" raw-launch --kind vibe -- "$0" "$@"
fi
if ! "$HOME/.local/bin/acc-vibe-hook" --prepare-launch "${VIBE_HOME:-$HOME/.vibe}" >/dev/null 2>&1; then
  printf '%s\n' 'ACC could not configure the Vibe session hook; check hooks.toml.' >&2
  exit 1
fi
export VIBE_ENABLE_UPDATE_CHECKS=false
exec "$HOME/.local/bin/vibe" "$@"
VIBE_WRAPPER
  run_as_target chmod +x "$bin_dir/vibe-acc"
  for command_name in "${acc_front_ends[@]}"; do
    run_as_target tee "$bin_dir/$command_name" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export ACC_TRACKER_STATE_DIR="${ACC_STATE_DIR}"
export ACC_TMUX_SESSION="${ACC_TMUX_SESSION}"
export ACC_QWEN_PARALLELISM="${ACC_QWEN_PARALLELISM:-1}"
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
export PROGRAMMING_PROMPTS_DIR="${programming_prompts_dir}"
# Read an agent prompt from arguments or the terminal.
read_agent_command_prompt() {
  local line prompt
  IFS= read -r line || return
  prompt="\$line"
  while IFS= read -r -t "\${ACC_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
    prompt="\${prompt}"\$'\n'"\${line}"
  done
  printf '%s' "\$prompt"
}

cmd="\$(basename "\$0")"
if [ "\$cmd" = "acc" ]; then
  cmd=""
fi

if [ -n "\$cmd" ] && [ "\$#" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then
  case "\$cmd" in
    ca|cx|cap|cca|cla|qa|ga|oa|na|oca)
      printf '%s prompt> ' "\$cmd" >&2
      if prompt="\$(read_agent_command_prompt)"; then
        if [ -z "\$prompt" ]; then
          exit 0
        fi
        set -- "\$prompt"
      fi
      ;;
    cr|ccr|nr|ocr)
      # Resume commands: empty input triggers agent's own session picker.
      # gr and the other history commands are not listed here so they open their
      # global list or picker instantly without prompting for input first.
      printf '%s prompt (or Enter for picker)> ' "\$cmd" >&2
      if prompt="\$(read_agent_command_prompt)"; then
        [ -n "\$prompt" ] && set -- "\$prompt"
      fi
      ;;
  esac
fi

if [ -n "\$cmd" ]; then
  exec "$command_center_script" "\$cmd" "\$@"
fi
exec "$command_center_script" "\$@"
EOF
    run_as_target chmod +x "$bin_dir/$command_name"
  done

  # OpenCode (oca/ocr/ocac) routes through the shared dispatcher like ca/ga/oa.
  # Default model and reasoning variant still come from the env file below.

  # Preserve session-wrap toggles across tracker reinstalls when the env file
  # already exists; otherwise default to wrap-on, restore-off at boot.
  local sessions_enabled_export='export ACC_SESSIONS=1'
  local sessions_restore_export='export ACC_SESSIONS_RESTORE_ON_BOOT=0'
  if [ -f "$env_file" ]; then
    local existing_sessions existing_restore
    existing_sessions="$(run_as_target grep '^export ACC_SESSIONS=' "$env_file" 2>/dev/null | tail -n1 || true)"
    existing_restore="$(run_as_target grep '^export ACC_SESSIONS_RESTORE_ON_BOOT=' "$env_file" 2>/dev/null | tail -n1 || true)"
    [ -n "$existing_sessions" ] && sessions_enabled_export="$existing_sessions"
    [ -n "$existing_restore" ] && sessions_restore_export="$existing_restore"
  fi

  local acc_openrouter_env_file
  if declare -F acc_project_env_file >/dev/null 2>&1; then
    acc_openrouter_env_file="$(acc_project_env_file "$acc_dir")"
  else
    acc_openrouter_env_file="${acc_dir}/.env"
  fi

  # Environment file with exports and shell functions
  run_as_target tee "$env_file" >/dev/null <<EOF
export ACC_OPENROUTER_ENV_FILE="${acc_openrouter_env_file}"
export ACC_TRACKER_TMUX_SESSION="${ACC_TRACKER_TMUX_SESSION}"
export ACC_TRACKER_SERVICE_NAME="${ACC_TRACKER_SERVICE_NAME}"
export ACC_TRACKER_STATUS_COMMAND="codex-agents-status"
export ACC_TRACKER_MONITOR_COMMAND="tmux attach -t ${ACC_TMUX_SESSION}"
export ACC_TRACKER_RESTART_COMMAND="systemctl --user restart ${ACC_SERVICE_NAME}"
export ACC_TMUX_SESSION="${ACC_TMUX_SESSION}"
export ACC_SERVICE_NAME="${ACC_SERVICE_NAME}"
export ACC_STATE_DIR="${ACC_STATE_DIR}"
export ACC_QWEN_PARALLELISM="${ACC_QWEN_PARALLELISM:-1}"
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
export ACC_MONITOR_COMMAND="tmux attach -t ${ACC_TMUX_SESSION}"
export PROGRAMMING_PROMPTS_DIR="${programming_prompts_dir}"
# ACC project path variables. ACC_PROJECT_DIR is the current checkout root;
# ACC_<PROJECT>_DIR is retained after visiting that project in this shell.
export ACC_PROJECT_ENV_HELPER="${project_env_helper}"
if [ -r "$TARGET_HOME/projects/linux_keyboard_workflows/default.json" ]; then
  export ACC_PROJECT_SHORTCUTS_FILE="\${ACC_PROJECT_SHORTCUTS_FILE:-$TARGET_HOME/projects/linux_keyboard_workflows/default.json}"
else
  export ACC_PROJECT_SHORTCUTS_FILE="\${ACC_PROJECT_SHORTCUTS_FILE:-$TARGET_HOME/projects/phrase_automation/default.json}"
fi
if [ -r "\$ACC_PROJECT_ENV_HELPER" ]; then
  . "\$ACC_PROJECT_ENV_HELPER"
  acc_update_project_env
  acc_install_project_env_prompt_hook
fi
# opencode (oca/ocr/ocac) defaults. Provider auth is handled by opencode itself
# via its own auth-login flow; no API key is managed here. (No backticks here:
# this heredoc is unquoted, so a backtick would run as command substitution.)
export OPENCODE_COMMAND="${opencode_command}"
export OPENCODE_MODEL="${opencode_model}"
export OPENCODE_VARIANT="${opencode_variant}"
${sessions_enabled_export}
${sessions_restore_export}

agent-command-center-monitor() {
  tmux attach -t "${ACC_TMUX_SESSION}"
}

codex-agents-status() {
  agent-command-center status "\$@"
}

codex-agents-lmstudio() {
  agent-command-center lmstudio-status "\$@"
}

codex-agents-shutdown-when-done() {
  agent-command-center request-shutdown "\$@"
}

codex-agents-cancel-shutdown() {
  agent-command-center cancel-shutdown "\$@"
}

codex-agents-reset() {
  agent-command-center reset "\$@"
}

codex-agents-silent() {
  agent-command-center silent "\$@"
}

codex-agents-speed() {
  agent-command-center speed "\$@"
}

codex-agents-volume() {
  agent-command-center volume "\$@"
}

codex-agents-goal-default() {
  agent-command-center goal-default "\$@"
}
EOF
  # Env files hold exports consumed by launchers and services; keep them
  # owner-only (0600) instead of tee's default 0644.
  run_as_target chmod 600 "$env_file" 2>/dev/null || true

  # Add bashrc sourcing hook
  run_as_target touch "$TARGET_HOME/.bashrc"
  if ! run_as_target grep -qs 'codex-agent-tracker/env' "$TARGET_HOME/.bashrc"; then
    run_as_target tee -a "$TARGET_HOME/.bashrc" >/dev/null <<'EOF'

if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  . "$HOME/.config/codex-agent-tracker/env"
fi
EOF
  fi

  # Enable systemd services. Boot refresh is ordered before the monitor, and
  # the refresh-only invocation must not recursively start either service.
  reload_systemd_daemon
  if [ "${ACC_HARNESS_REFRESH_ONLY:-0}" != 1 ] || user_unit_is_current "$ACC_TRACKER_SERVICE_NAME"; then
    run_as_target systemctl --user disable "$ACC_TRACKER_SERVICE_NAME" >/dev/null 2>&1 || true
  fi
  if [ "${ACC_SKIP_SERVICE_START-0}" = "1" ]; then
    user_unit_is_current "$ACC_SERVICE_NAME" ||
      run_as_target systemctl --user enable "$ACC_SERVICE_NAME" || true
    user_unit_is_current acc-usb-backup.service ||
      run_as_target systemctl --user enable acc-usb-backup.service || true
  else
    enable_systemd_service "$ACC_SERVICE_NAME"
    enable_systemd_service acc-usb-backup.service
  fi
  # Optional linger step; invalid ACC_ENABLE_LINGER values fail the install.
  enable_target_user_linger "$TARGET_USER" || return 1
  ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=1
  printf 'None\n'
}

# install_kitty_terminal_description_integration ACC_DIR — link Agent Command
# Center with the standalone Kitty terminal title repository when it is checked
# out as a sibling. The Kitty repo owns its own OpenRouter env file and Kitty
# remote-control setup; ACC only points its installer at the source .env that
# holds the OpenRouter key (via KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV), and the
# Kitty installer extracts only OPENROUTER_API_KEY from it. Missing checkouts are
# tolerated so ACC remains independently installable.
install_kitty_terminal_description_integration() {
  local acc_dir="$1"
  local repo_dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  local source_env=""

  # Resolve through the primary checkout so an installer run from a task
  # worktree still hands the Kitty installer the long-lived key file.
  local candidate
  for candidate in "$acc_dir" "$SCRIPT_DIR"; do
    [ -n "$candidate" ] || continue
    if declare -F acc_project_env_file >/dev/null 2>&1; then
      candidate="$(acc_project_env_file "$candidate")"
    else
      candidate="$candidate/.env"
    fi
    if [ -f "$candidate" ]; then
      source_env="$candidate"
      break
    fi
  done

  if [ -x "$repo_dir/install.sh" ]; then
    msg "Installing linked linux_kitty_terminal_description repository"
    # Inherit privilege (plain bash) rather than run_as_target. That installer
    # resolves its target user/home from SUDO_USER; run_as_target's `sudo -u`
    # resets SUDO_USER to root inside, so it would resolve root and install into
    # /root. Under the master's single sudo, plain bash keeps SUDO_USER=<desktop
    # user> so it installs into the right home, dropping to the user internally.
    # --default keeps it non-interactive (component_main would otherwise open its
    # TTY submenu and hang the run).
    KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV="$source_env" \
      bash "$repo_dir/install.sh" --default
  else
    msg "linux_kitty_terminal_description repo not found at '$repo_dir'; skipping linked title installer"
  fi
}

# configure_kitty_titles — selectable component that installs the linked
# linux_kitty_terminal_description repository, providing OpenRouter-summarized
# Kitty prompt titles. Default-on but fully optional: when deselected the tracker
# keeps working and simply falls back to raw-prompt titles. Clones the sibling
# repository on demand (like the TTS and LM Studio components) so a clean home
# can reproduce the feature, then delegates to the auto-detecting installer
# helper. Resolves the ACC source directory the same way the core tracker does.
configure_kitty_titles() {
  local acc_dir="${ACC_DIR:-}"
  if [ -z "$acc_dir" ] || [ ! -d "$acc_dir/scripts" ]; then
    acc_dir="$SCRIPT_DIR"
  fi

  local repo_dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  # Prefer the allowlist-gated wrapper from install_standalone.sh when present;
  # otherwise the shared helper still enforces ISC_REPO_URL_ALLOWLIST (fail
  # closed) at clone time.
  local ensure_fn=ensure_linked_repository
  declare -F acc_ensure_linked_repository >/dev/null 2>&1 && ensure_fn=acc_ensure_linked_repository
  "$ensure_fn" \
    "linux_kitty_terminal_description" \
    "$repo_dir" \
    "$KITTY_TERMINAL_DESCRIPTION_REPO_URL" || {
      msg "linux_kitty_terminal_description repository unavailable; skipping linked title installer"
      return 0
    }

  install_kitty_terminal_description_integration "$acc_dir"
}

# configure_claude_notifications — Install the Claude AGENTS.md loader and wire
#   its SessionStart hook into the target's ~/.claude/settings.json.
#   load_project_agents.py injects each project's AGENTS.md at session start so
#   Claude Code shares the single source of truth Codex already reads (no
#   per-project CLAUDE.md or symlink needed).  The settings merge is idempotent,
#   removes the retired ACC-owned notify_agent.py hook, and preserves unrelated
#   keys and any hooks the user added themselves. The bottom status bar is wired
#   by linux_codex_claude_code_setup from the standalone
#   claude_code_status_bar rendering asset.
configure_claude_notifications() {
  local scripts_source="${AGENT_SCRIPTS_DIR:-${ACC_DIR:-$SCRIPT_DIR}}/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  local installer_config="$scripts_source/installer_config.py"
  if [ ! -f "$installer_config" ]; then
    installer_config="$ACC_TRACKER_LIB_DIR/../scripts/installer_config.py"
  fi
  local claude_dir="$TARGET_HOME/.claude"
  local agents_script="$claude_dir/load_project_agents.py"
  local settings_file="$claude_dir/settings.json"

  run_as_target mkdir -p "$claude_dir"
  run_as_target install -D -m 0755 "$scripts_source/load_project_agents.py" "$agents_script"
  run_as_target install -D -m 0644 "$scripts_source/acc_logging_utils.py" "$claude_dir/acc_logging_utils.py"

  run_as_target python3 "$installer_config" \
    configure-claude-notifications "$settings_file" "$agents_script"
}

# ── TTS voice pre-warming ────────────────────────────────────────────────────

# prewarm_codex_agent_tracker_start_voices CODEx_HOME VOICE LABELS... — Pre-warm
# TTS voices for agent start/end announcements to reduce latency on first use.
#   Args:
#     $1: Codex home directory (for voice cache)
#     $2: Voice name (e.g., "af_heart")
#     $3+: Agent label names (e.g., "Local" "Local 1" "Local 2")
prewarm_codex_agent_tracker_start_voices() {
  local codex_home="$1"
  local voice="$2"
  shift 2

  if [ -z "$voice" ] || [ "$#" -eq 0 ]; then
    return 0
  fi

  local tracker_script="$TARGET_HOME/.local/bin/$ACC_TRACKER_COMMAND"
  if [ ! -x "$tracker_script" ]; then
    return 0
  fi

  local label suffix
  for label in "$@"; do
    for suffix in started ended; do
      run_as_target env \
        ACC_TRACKER_STATE_DIR="$ACC_TRACKER_STATE_DIR" \
        "$tracker_script" voice \
        --text "$label $suffix" \
        --voice "$voice" \
        --codex-home "$codex_home" \
        --no-play >/dev/null 2>&1 || true
    done
  done
}
