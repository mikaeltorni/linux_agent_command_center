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
# TARGET_HOME, SCRIPT_DIR, QWEN_CODEX_HOME, QWEN_CODEX_TTS_VOICE, etc.

# ── Agent Command Center configuration ───────────────────────────────────────

# install_kilo_cli_wrapper — Install tracked Kilo CLI and ka helper wrappers.
#   Creates:
#     - ~/.local/bin/kilo: a transparent tracked wrapper around @kilocode/cli.
#     - ~/.kilo/command/ka: a Kilo command bridge into agent-command-center ka.
#   It also creates default Kilo config files only when missing so existing
#   provider credentials are preserved.
install_kilo_cli_wrapper() {
  msg "Installing Kilo CLI wrapper"

  local bin_dir="$TARGET_HOME/.local/bin"
  local kilo_config_dir="${TARGET_HOME}/.config/kilo"
  local kilo_command_dir="${TARGET_HOME}/.kilo/command"
  local kilo_jsonc="${kilo_config_dir}/kilo.jsonc"
  local kilo_opencode_json="${kilo_config_dir}/opencode.json"

  run_as_target mkdir -p "$bin_dir" "$kilo_config_dir" "$kilo_command_dir"

  run_as_target tee "$bin_dir/kilo" >/dev/null <<'EOF'
#!/usr/bin/env bash
# kilo — Agent Command Center tracked wrapper for Kilo CLI
# Wraps the real Kilo CLI with tracker/TTS start and finish hooks.

set -euo pipefail

export CODEX_AGENT_LABEL="${CODEX_AGENT_LABEL:-Kilo Agent}"
export CODEX_AGENT_DISPLAY="${CODEX_AGENT_DISPLAY:-Kilo Agent}"
export CODEX__TTS_VOICE="${CODEX__TTS_VOICE:-__KILO_TTS_VOICE__}"
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"

tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="kilo-$$-$(date +%s)-${RANDOM:-0}"
self="$(readlink -f "$0" 2>/dev/null || printf '%s\n' "$0")"
real_kilo=""

# Return whether a Kilo executable candidate is usable.
candidate_is_usable_kilo() {
  local candidate="$1"
  local candidate_real
  [ -n "$candidate" ] || return 1
  [ -x "$candidate" ] || return 1
  candidate_real="$(readlink -f "$candidate" 2>/dev/null || printf '%s\n' "$candidate")"
  [ "$candidate_real" != "$self" ]
}

if candidate_is_usable_kilo "${KILO_BIN:-}"; then
  real_kilo="$KILO_BIN"
fi

if [ -z "$real_kilo" ]; then
  for candidate in /usr/local/bin/kilo /usr/bin/kilo "$HOME/.npm-global/bin/kilo" /usr/local/bin/kilocode /usr/bin/kilocode "$HOME/.npm-global/bin/kilocode"; do
    if candidate_is_usable_kilo "$candidate"; then
      real_kilo="$candidate"
      break
    fi
  done
fi

if [ -z "$real_kilo" ]; then
  printf 'Unable to find the real Kilo CLI outside %s\n' "$self" >&2
  exit 127
fi

kilo_args=("$@")
if [ "${KILO_AUTO_APPROVE:-1}" = "1" ] && [ "${kilo_args[0]:-}" = "run" ]; then
  has_auto_flag=0
  for arg in "${kilo_args[@]}"; do
    case "$arg" in
      --auto|--dangerously-skip-permissions)
        has_auto_flag=1
        ;;
    esac
  done
  if [ "$has_auto_flag" = "0" ]; then
    kilo_args=(run --auto "${kilo_args[@]:1}")
  fi
fi

# Register the current Kilo run with the tracker.
start_kilo_tracking() {
  local token="$1"
  if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" = "1" ] || [ ! -x "$tracker" ]; then
    return 0
  fi
  "$tracker" start --quiet \
    --token "$token" \
    --label "$CODEX_AGENT_LABEL" \
    --kind kilo \
    --pid "$$" \
    --cwd "$PWD" \
    --command "kilo ${kilo_args[*]}" \
    --voice "$CODEX__TTS_VOICE" \
    --codex-home "$CODEX_HOME" \
    --project-path "${CODEX_AGENT_PROJECT_PATH:-}" \
    --project-name "${CODEX_AGENT_PROJECT_NAME:-}" \
    --instance-number "${CODEX_AGENT_INSTANCE:-}" \
    --agent-display "${CODEX_AGENT_DISPLAY:-Kilo Agent}" \
    --queue-id "${CODEX_AGENT_QUEUE_ID:-}" || true
}

# Finish the current Kilo tracker record.
finish_kilo_tracking() {
  local token="$1"
  local status="$2"
  if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" = "1" ] || [ ! -x "$tracker" ]; then
    return 0
  fi
  "$tracker" finish --quiet --token "$token" --status "$status" || true
}

start_kilo_tracking "$agent_run_id"

# Finish the current agent tracker record.
finish_agent_tracking() {
  local status=$?
  trap - EXIT INT TERM
  finish_kilo_tracking "$agent_run_id" "$status"
  exit "$status"
}

trap finish_agent_tracking EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Read one Kilo follow-up prompt.
read_kilo_followup() {
  local line prompt
  IFS= read -r line || return
  prompt="$line"
  while IFS= read -r -t "${AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
    prompt="${prompt}"$'\n'"${line}"
  done
  printf '%s' "$prompt"
}

# Return whether interactive Kilo follow-up is enabled.
should_prompt_for_kilo_followup() {
  local arg
  [ "${KILO_AGENT_WAIT_FOR_FOLLOWUP:-1}" = "1" ] || return 1
  [ -t 0 ] && [ -t 1 ] || return 1
  [ "${kilo_args[0]:-}" = "run" ] || return 1
  for arg in "${kilo_args[@]}"; do
    case "$arg" in
      -h|--help|--version|--format=json|--format)
        return 1
        ;;
    esac
  done
  return 0
}

# Run the interactive Kilo follow-up loop.
prompt_for_kilo_followup() {
  local followup
  while true; do
    printf 'ka follow-up> ' >&2
    if ! followup="$(read_kilo_followup)"; then
      return 0
    fi
    if [ -z "$followup" ]; then
      return 0
    fi
    kilo_args=(run --continue "$followup")
    if [ "${KILO_AUTO_APPROVE:-1}" = "1" ]; then
      kilo_args=(run --continue --auto "$followup")
    fi
    local followup_token
    followup_token="kilo-followup-$$-$(date +%s)-${RANDOM:-0}"
    start_kilo_tracking "$followup_token"
    set +e
    "$real_kilo" "${kilo_args[@]}"
    local status=$?
    set -e
    finish_kilo_tracking "$followup_token" "$status"
    if [ "$status" -ne 0 ]; then
      return "$status"
    fi
  done
}

set +e
"$real_kilo" "${kilo_args[@]}"
status=$?
set -e
if [ "$status" -eq 0 ] && should_prompt_for_kilo_followup; then
  prompt_for_kilo_followup
  status=$?
fi
exit "$status"
EOF

  local kilo_tts_voice="${KILO_TTS_VOICE:-af_sarah}"
  run_as_target sed -i "s/__KILO_TTS_VOICE__/${kilo_tts_voice//\//\\/}/g" "$bin_dir/kilo"
  run_as_target chmod +x "$bin_dir/kilo"

  if [ ! -f "$kilo_jsonc" ]; then
    run_as_target tee "$kilo_jsonc" >/dev/null <<'EOF'
{
  "$schema": "https://app.kilo.ai/config.json",
  "permission": "allow",
  "instructions": ["AGENTS.md"]
}
EOF
  fi

  if [ ! -f "$kilo_opencode_json" ]; then
    run_as_target tee "$kilo_opencode_json" >/dev/null <<'EOF'
{
  "$schema": "https://app.kilo.ai/config.json",
  "permission": "allow",
  "instructions": ["AGENTS.md"]
}
EOF
  fi

  run_as_target tee "$kilo_command_dir/ka" >/dev/null <<'EOF'
#!/usr/bin/env bash
# ka — Kilo Agent command bridge for Kilo CLI custom commands.

set -euo pipefail

# Read an agent prompt from arguments or the terminal.
read_agent_command_prompt() {
  local line prompt
  IFS= read -r line || return
  prompt="$line"
  while IFS= read -r -t "${AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
    prompt="${prompt}"$'\n'"${line}"
  done
  printf '%s' "$prompt"
}

if [ "$#" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then
  printf 'ka prompt> ' >&2
  if prompt="$(read_agent_command_prompt)"; then
    if [ -z "$prompt" ]; then
      exit 0
    fi
    set -- "$prompt"
  fi
fi

exec "$HOME/.local/bin/agent-command-center" ka "$@"
EOF
  run_as_target chmod +x "$kilo_command_dir/ka"

  prewarm_codex_agent_tracker_start_voices "$TARGET_HOME/.codex" "${KILO_TTS_VOICE:-af_sarah}" "Kilo Agent"
}

# configure_codex_agent_tracker — Install and configure the agent command center.
#   Sets up:
#     - codex-agent-tracker binary (from scripts/)
#     - agent-command-center binary (from scripts/)
#     - lmstudio-log-runner wrapper script
#     - tmux runner script with monitor/queue-worker/lmstudio/shell windows
#     - systemd user services for both tracker and command center
#     - Shell helper commands: ca, cca, qa, cr, ccr, qr, fr, acc
#     - Environment file with exports and shell functions
#     - .bashrc sourcing hook
configure_codex_agent_tracker() {
  msg "Configuring Agent Command Center"

  apt_install tmux python3 ffmpeg

  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local kitty_config_dir="$TARGET_HOME/.config/kitty"
  local kitty_config_file="$kitty_config_dir/kitty.conf"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local tracker_script="$bin_dir/$CODEX_AGENT_TRACKER_COMMAND"
  local command_center_script="$bin_dir/$AGENT_COMMAND_CENTER_COMMAND"

  run_as_target mkdir -p "$kitty_config_dir"
  if [ ! -f "$kitty_config_file" ] || ! grep -Eq '^[[:space:]]*allow_remote_control[[:space:]]+yes([[:space:]]*(#.*)?)?$' "$kitty_config_file"; then
    run_as_target tee -a "$kitty_config_file" >/dev/null <<'EOF'

# Required for Agent Command Center to keep ca/qa prompt titles in Kitty tabs.
allow_remote_control yes
EOF
  fi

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
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"

# Start the persistent command-center tmux session.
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

  # ── Kilo CLI wrapper installation ──────────────────────────────────────────

  install_kilo_cli_wrapper

  # Shell helper commands: ca, cca, ka, qa, cr, ccr, qr, fr, acc
  # Commit-mode aliases: cac, ccc, kac, qac
  for command_name in ca cca qa cr ccr qr fr ka acc cac ccc kac qac; do
    run_as_target tee "$bin_dir/$command_name" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
# Read an agent prompt from arguments or the terminal.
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
    ca|cca|qa|ka)
      printf '%s prompt> ' "\$cmd" >&2
      if prompt="\$(read_agent_command_prompt)"; then
        if [ -z "\$prompt" ]; then
          exit 0
        fi
        set -- "\$prompt"
      fi
      ;;
    cr|ccr)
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
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
export AGENT_COMMAND_CENTER_MONITOR_COMMAND="tmux attach -t ${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"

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

# Update terminal metadata before each shell prompt.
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

# install_agent_command_center_skills — Install bundled agent skills.
#   Args:
#     (none) — uses PROGRAMMING_PROMPTS_DIR for the source of truth.
#   Returns:
#     0 after copying available bundled skills, or when no bundled skill exists.
install_agent_command_center_skills() {
  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  if [ -z "$prompts_dir" ] || [ ! -d "$prompts_dir" ]; then
    msg "programming_prompts repo not found at '$prompts_dir'; skipping skill install"
    return 0
  fi

  # The commit skill may live at skills/commit or under a plugin
  # (plugins/*/skills/commit). Resolve whichever exists.
  local commit_skill_source="" candidate
  if [ -f "$prompts_dir/skills/commit/SKILL.md" ]; then
    commit_skill_source="$prompts_dir/skills/commit/SKILL.md"
  else
    for candidate in "$prompts_dir"/plugins/*/skills/commit/SKILL.md; do
      if [ -f "$candidate" ]; then
        commit_skill_source="$candidate"
        break
      fi
    done
  fi

  if [ -z "$commit_skill_source" ]; then
    msg "Commit skill not found under '$prompts_dir'; skipping skill install"
    return 0
  fi

  local commit_skill_target="$TARGET_HOME/programming_prompts/skills/commit/SKILL.md"
  run_as_target install -D -m 0644 "$commit_skill_source" "$commit_skill_target"
}

# install_claude_code — Install Claude Code and shared Claude plugins/skills.
#   Uses Anthropic's native installer and keeps programming_prompts as the
#   source of truth for user-wide Claude extensions.
install_claude_code() {
  msg "Installing Claude Code"

  run_as_target bash -c '
    set -euo pipefail
    export PATH="$HOME/.local/bin:$PATH"
    if ! command -v claude >/dev/null 2>&1; then
      curl -fsSL https://claude.ai/install.sh | bash
    fi
    # The native installer drops claude into ~/.local/bin, which may not be on
    # PATH in this non-interactive shell; resolve it explicitly before updating.
    claude_bin="$(command -v claude || true)"
    [ -x "$claude_bin" ] || claude_bin="$HOME/.local/bin/claude"
    if [ -x "$claude_bin" ]; then
      # Track the "latest" channel and pull updates on every installer run so
      # this machine never lags behind upstream Claude Code. The stable
      # channel can trail by multiple point releases.
      "$claude_bin" install latest || true
      "$claude_bin" update || true
    fi
  '

  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  local claude_skills_dir="$TARGET_HOME/.claude/skills"
  local plugin_dir skill_dir plugin_name

  run_as_target mkdir -p "$claude_skills_dir"
  if [ -d "$prompts_dir/plugins" ]; then
    for plugin_dir in "$prompts_dir"/plugins/*; do
      [ -f "$plugin_dir/.codex-plugin/plugin.json" ] || continue
      plugin_name="$(basename "$plugin_dir")"
      run_as_target mkdir -p "$claude_skills_dir/$plugin_name"
      run_as_target cp -a "$plugin_dir/." "$claude_skills_dir/$plugin_name/"
      if [ -f "$claude_skills_dir/$plugin_name/.codex-plugin/plugin.json" ]; then
        run_as_target mkdir -p "$claude_skills_dir/$plugin_name/.claude-plugin"
        run_as_target cp \
          "$claude_skills_dir/$plugin_name/.codex-plugin/plugin.json" \
          "$claude_skills_dir/$plugin_name/.claude-plugin/plugin.json"
      fi
    done
  fi

  if [ -d "$prompts_dir/skills" ]; then
    for skill_dir in "$prompts_dir"/skills/*; do
      [ -f "$skill_dir/SKILL.md" ] || continue
      run_as_target mkdir -p "$claude_skills_dir/$(basename "$skill_dir")"
      run_as_target cp -a "$skill_dir/." "$claude_skills_dir/$(basename "$skill_dir")/"
    done
  fi

  configure_claude_notifications
}

# configure_claude_notifications — Install the Claude TTS notification scripts
#   and wire the SessionStart/Stop hooks into the target's
#   ~/.claude/settings.json.  Both hooks call the same notify_agent.py script so
#   start and finish announcements stay identical to the Codex/Local/Kilo
#   runtimes.  The settings merge is idempotent and preserves unrelated keys.
#   The bottom status bar lives in the standalone claude_code_status_bar
#   repository, configured by linux_programming_setup.
configure_claude_notifications() {
  local scripts_source="${AGENT_SCRIPTS_DIR:-${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}}/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  local claude_dir="$TARGET_HOME/.claude"
  local notify_script="$claude_dir/notify_agent.py"
  local settings_file="$claude_dir/settings.json"

  run_as_target mkdir -p "$claude_dir"
  run_as_target install -D -m 0755 "$scripts_source/notify_agent.py" "$notify_script"

  run_as_target env \
    CLAUDE_SETTINGS_FILE="$settings_file" \
    CLAUDE_NOTIFY_SCRIPT="$notify_script" \
    python3 - <<'PY'
import json
import os
from pathlib import Path

settings_file = Path(os.environ["CLAUDE_SETTINGS_FILE"])
notify_cmd = f"python3 {os.environ['CLAUDE_NOTIFY_SCRIPT']}"

try:
    settings = json.loads(settings_file.read_text())
    if not isinstance(settings, dict):
        settings = {}
except Exception:
    settings = {}

hook_entry = {"matcher": "", "hooks": [{"type": "command", "command": notify_cmd}]}
hooks = settings.setdefault("hooks", {})
for event in ("SessionStart", "Stop"):
    hooks[event] = [hook_entry]

settings_file.parent.mkdir(parents=True, exist_ok=True)
settings_file.write_text(json.dumps(settings, indent=2) + "\n")
PY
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
