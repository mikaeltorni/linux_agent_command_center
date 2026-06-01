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
# Also depends on global variables: CODEX_AGENT_TRACKER_*, AGENT_COMMAND_CENTER_*,
# TARGET_HOME, SCRIPT_DIR, QWEN_CODEX_HOME, QWEN_CODEX_TTS_VOICE, FREELLMAPI_*, etc.

# ── Agent Command Center configuration ───────────────────────────────────────

# configure_codex_agent_tracker — Install and configure the agent command center.
#   Sets up:
#     - codex-agent-tracker binary (from scripts/)
#     - agent-command-center binary (from scripts/)
#     - lmstudio-log-runner wrapper script
#     - tmux runner script with monitor/queue-worker/lmstudio/shell windows
#     - systemd user services for both tracker and command center
#     - Shell helper commands: ca, qa, cr, qr, fla, fr, acc
#     - Environment file with exports and shell functions
#     - .bashrc sourcing hook
configure_codex_agent_tracker() {
  msg "Configuring Agent Command Center"

  apt_install tmux python3 ffmpeg

  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local tracker_script="$bin_dir/$CODEX_AGENT_TRACKER_COMMAND"
  local command_center_script="$bin_dir/$AGENT_COMMAND_CENTER_COMMAND"

  # Resolve agent_command_center directory (cloned repo) or fall back to SCRIPT_DIR
  local acc_dir="${AGENT_COMMAND_CENTER_DIR:-}"
  if [ -z "$acc_dir" ] || [ ! -d "$acc_dir/scripts" ]; then
    acc_dir="$SCRIPT_DIR"
  fi

  # Resolve programming.md: try cloned repos first, then SCRIPT_DIR
  local programming_md=""
  if [ -n "${PROGRAMMING_PROMPTS_DIR:-}" ] && [ -f "$PROGRAMMING_PROMPTS_DIR/programming.md" ]; then
    programming_md="$PROGRAMMING_PROMPTS_DIR/programming.md"
  elif [ -n "${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-}" ] && [ -f "$AGENT_COMMAND_CENTER_PROGRAMMING_MD" ]; then
    programming_md="$AGENT_COMMAND_CENTER_PROGRAMMING_MD"
  elif [ -f "$acc_dir/AGENTS.md" ]; then
    # Use AGENTS.md from acc as fallback (it contains the merged programming guidelines)
    programming_md="$acc_dir/AGENTS.md"
  fi

  local activation_script=""
  if [ -d "$acc_dir/scripts" ] && [ -f "$acc_dir/scripts/activate_agent_instructions.sh" ]; then
    activation_script="$acc_dir/scripts/activate_agent_instructions.sh"
  elif [ -f "$SCRIPT_DIR/scripts/activate_agent_instructions.sh" ]; then
    activation_script="$SCRIPT_DIR/scripts/activate_agent_instructions.sh"
  fi

  local tmux_runner="$bin_dir/codex-agent-tracker-tmux-runner"
  local lmstudio_log_runner="$bin_dir/codex-agent-tracker-lmstudio-log-runner"
  local env_file="$config_dir/env"
  local service_file="$systemd_dir/$CODEX_AGENT_TRACKER_SERVICE_NAME"
  local command_center_service_file="$systemd_dir/$AGENT_COMMAND_CENTER_SERVICE_NAME"

  run_as_target mkdir -p "$bin_dir" "$config_dir" "$systemd_dir" "$AGENT_COMMAND_CENTER_STATE_DIR"

  # Install from acc_dir if available, otherwise fall back to SCRIPT_DIR
  local scripts_source="$acc_dir/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  run_as_target install -D -m 0755 "$scripts_source/codex-agent-tracker" "$tracker_script"
  run_as_target install -D -m 0755 "$scripts_source/agent-command-center" "$command_center_script"
  run_as_target install -D -m 0644 "$scripts_source/agent_command_center_activation.py" "$bin_dir/agent_command_center_activation.py"
  install_agent_command_center_skills "$acc_dir"

  # LM Studio log runner — streams model logs to the tracker
  run_as_target tee "$lmstudio_log_runner" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

tracker="${tracker_script}"
export PATH="$TARGET_HOME/.lmstudio/bin:$TARGET_HOME/.local/bin:\$PATH"
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"

if ! command -v lms >/dev/null 2>&1; then
  echo "lms CLI not found"
  sleep infinity
fi

lms_cli="$TARGET_HOME/.lmstudio/bin/lms"
if [ ! -x "\$lms_cli" ]; then
  lms_cli="\$(command -v lms || true)"
fi
if [ -z "\$lms_cli" ]; then
  echo "lms CLI not found"
  sleep infinity
fi

"\$lms_cli" log stream --source model --json --stats 2>/tmp/lms-codex-agent-tracker.log | while IFS= read -r line; do
  printf '%s\n' "\$line" | "\$tracker" lmstudio-log || true
done
EOF
  run_as_target chmod +x "$lmstudio_log_runner"

  # Tmux runner — starts monitor, queue-worker, lmstudio log, and shell windows
  run_as_target tee "$tmux_runner" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

session="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
tracker="${tracker_script}"
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_WORKSPACE_COUNT="${AGENT_COMMAND_CENTER_WORKSPACE_COUNT:-8}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
export AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT="${activation_script}"

start_agent_command_center_session() {
  if tmux has-session -t "\$session" 2>/dev/null; then
    return 0
  fi
  tmux new-session -d -s "\$session" -n monitor "\$tracker monitor"
  tmux new-window -t "\$session:" -n qwen-queue "\$tracker queue-worker"
  tmux new-window -t "\$session:" -n lmstudio "${lmstudio_log_runner}"
  tmux new-window -t "\$session:" -n shell "\${SHELL:-/bin/bash}"
  tmux select-window -t "\$session:monitor"
}

while true; do
  start_agent_command_center_session
  sleep "\${AGENT_COMMAND_CENTER_TMUX_KEEPALIVE_SECONDS:-10}"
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
ExecStop=-/usr/bin/tmux kill-session -t ${AGENT_COMMAND_CENTER_TMUX_SESSION}

[Install]
WantedBy=default.target
EOF

  run_as_target cp "$service_file" "$command_center_service_file"

  # Shell helper commands: ca, qa, cr, qr, fla, fr, acc
  for command_name in ca qa cr qr fla fr acc; do
    run_as_target tee "$bin_dir/$command_name" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_WORKSPACE_COUNT="${AGENT_COMMAND_CENTER_WORKSPACE_COUNT:-8}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
export AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT="${activation_script}"
read_agent_command_prompt() {
  local line prompt
  IFS= read -r line || return
  prompt="\$line"
  while IFS= read -r -t "\${AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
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
    ca|qa|fla)
      printf '%s prompt> ' "\$cmd" >&2
      if prompt="\$(read_agent_command_prompt)"; then
        if [ -z "\$prompt" ]; then
          exit 0
        fi
        set -- "\$prompt"
      fi
      ;;
    cr)
      # Resume commands: empty input triggers agent's own session picker.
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

  # Environment file with exports and shell functions
  run_as_target tee "$env_file" >/dev/null <<EOF
export CODEX_AGENT_TRACKER_TMUX_SESSION="${CODEX_AGENT_TRACKER_TMUX_SESSION}"
export CODEX_AGENT_TRACKER_SERVICE_NAME="${CODEX_AGENT_TRACKER_SERVICE_NAME}"
export CODEX_AGENT_TRACKER_STATUS_COMMAND="codex-agents-status"
export CODEX_AGENT_TRACKER_MONITOR_COMMAND="tmux attach -t ${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export CODEX_AGENT_TRACKER_RESTART_COMMAND="systemctl --user restart ${AGENT_COMMAND_CENTER_SERVICE_NAME}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_SERVICE_NAME="${AGENT_COMMAND_CENTER_SERVICE_NAME}"
export AGENT_COMMAND_CENTER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_WORKSPACE_COUNT="${AGENT_COMMAND_CENTER_WORKSPACE_COUNT:-8}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_MONITOR_COMMAND="tmux attach -t ${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
export AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT="${activation_script}"

agent-command-center-monitor() {
  tmux attach -t "${AGENT_COMMAND_CENTER_TMUX_SESSION}"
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

_codex_agent_tracker_prompt_hook() {
  if [ -n "\${CODEX_AGENTS_SHUTDOWN_WHEN_DONE:-}" ]; then
    CODEX_AGENTS_SHUTDOWN_WHEN_DONE="\$CODEX_AGENTS_SHUTDOWN_WHEN_DONE" agent-command-center shell-hook
    unset CODEX_AGENTS_SHUTDOWN_WHEN_DONE
  fi
}
EOF

  # Add bashrc sourcing hook
  run_as_target touch "$TARGET_HOME/.bashrc"
  if ! run_as_target grep -qs 'codex-agent-tracker/env' "$TARGET_HOME/.bashrc"; then
    run_as_target tee -a "$TARGET_HOME/.bashrc" >/dev/null <<'EOF'

if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  . "$HOME/.config/codex-agent-tracker/env"
fi
EOF
  fi

  # Enable systemd services
  reload_systemd_daemon
  run_as_target systemctl --user disable "$CODEX_AGENT_TRACKER_SERVICE_NAME" >/dev/null 2>&1 || true
  enable_systemd_service "$AGENT_COMMAND_CENTER_SERVICE_NAME"
  loginctl enable-linger "$TARGET_USER" || true
}

# install_agent_command_center_skills ACC_DIR — Install bundled agent skills.
#   Args:
#     ACC_DIR: Agent Command Center repository path that contains .agents/skills.
#   Returns:
#     0 after copying available bundled skills, or when no bundled skill exists.
install_agent_command_center_skills() {
  local acc_dir="$1"
  local commit_skill_source="$acc_dir/.agents/skills/commit/SKILL.md"
  local commit_skill_target="$TARGET_HOME/.agents/skills/commit/SKILL.md"

  if [ ! -f "$commit_skill_source" ] && [ -f "$SCRIPT_DIR/.agents/skills/commit/SKILL.md" ]; then
    commit_skill_source="$SCRIPT_DIR/.agents/skills/commit/SKILL.md"
  fi

  if [ ! -f "$commit_skill_source" ]; then
    msg "Bundled commit skill not found; skipping skill install"
    return 0
  fi

  run_as_target install -D -m 0644 "$commit_skill_source" "$commit_skill_target"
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

  local tracker_script="$TARGET_HOME/.local/bin/$CODEX_AGENT_TRACKER_COMMAND"
  if [ ! -x "$tracker_script" ]; then
    return 0
  fi

  local label suffix
  for label in "$@"; do
    for suffix in started ended; do
      run_as_target env \
        CODEX_AGENT_TRACKER_STATE_DIR="$CODEX_AGENT_TRACKER_STATE_DIR" \
        "$tracker_script" voice \
        --text "$label $suffix" \
        --voice "$voice" \
        --codex-home "$codex_home" \
        --no-play >/dev/null 2>&1 || true
    done
  done
}
