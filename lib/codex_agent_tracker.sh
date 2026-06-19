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

ACC_TRACKER_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=/dev/null
source "$ACC_TRACKER_LIB_DIR/kilo_cli.sh"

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

  local tts_speed_export=""
  local tts_volume_export=""
  if [ -n "${AGENT_COMMAND_CENTER_TTS_SPEED:-}" ]; then
    tts_speed_export="export AGENT_COMMAND_CENTER_TTS_SPEED=\"${AGENT_COMMAND_CENTER_TTS_SPEED}\""
  fi
  if [ -n "${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-}" ]; then
    if [ "${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT}" != "125" ] || [ ! -s "${AGENT_COMMAND_CENTER_STATE_DIR}/tts-volume" ]; then
      tts_volume_export="export AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT=\"${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT}\""
    fi
  fi

  # Install from acc_dir if available, otherwise fall back to SCRIPT_DIR
  local scripts_source="$acc_dir/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  run_as_target install -D -m 0755 "$scripts_source/codex-agent-tracker" "$tracker_script"
  run_as_target install -D -m 0755 "$scripts_source/agent-command-center" "$command_center_script"
  run_as_target install -D -m 0644 "$scripts_source/agent_command_center_activation.py" "$bin_dir/agent_command_center_activation.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"
  run_as_target install -D -m 0644 "$scripts_source/openrouter_summarizer.py" "$bin_dir/openrouter_summarizer.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_project_context.py" "$bin_dir/tracker_project_context.py"
  # Drop the obsolete Local/Qwen goal-mode helper from earlier installs.
  run_as_target rm -f "$bin_dir/goal_completion.py"
  install_agent_command_center_skills "$acc_dir"
  install_kitty_terminal_description_integration "$acc_dir"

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
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
# TTS speed/volume are resolved by the tracker as: env var (if set) > acc
# speed/volume saved value > built-in default. Only bake an export here when the
# operator explicitly configured one (e.g. in defaults.sh); never freeze a
# default, which would shadow the acc speed/volume commands.
${tts_speed_export}
${tts_volume_export}
if [ "\${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-}" = "125" ] && [ -s "\${CODEX_AGENT_TRACKER_STATE_DIR}/tts-volume" ]; then
  unset AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT
fi
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
runner_lock="\${CODEX_AGENT_TRACKER_STATE_DIR}/tmux-runner.lock"

mkdir -p "\$CODEX_AGENT_TRACKER_STATE_DIR"
exec 9>"\$runner_lock"
if ! flock -n 9; then
  echo "Another Agent Command Center tmux runner is already active." >&2
  exit 0
fi

# Start the persistent command-center tmux session.
agent_command_center_session_exists() {
  tmux list-sessions -F '#S' 2>/dev/null | grep -Fx -- "\$session" >/dev/null
}

# Return whether a named command-center tmux window exists.
agent_command_center_window_exists() {
  local window_name="\$1"
  tmux list-windows -t "\$session" -F '#W' 2>/dev/null | grep -Fx -- "\$window_name" >/dev/null
}

# Create the command-center tmux session and its worker windows when missing.
start_agent_command_center_session() {
  if ! agent_command_center_session_exists; then
    tmux new-session -d -s "\$session" -n monitor "\$tracker monitor" || return 0
    sleep 0.2
  fi
  if ! agent_command_center_session_exists; then
    return 0
  fi
  if ! agent_command_center_window_exists monitor; then
    tmux new-window -t "\$session:" -n monitor "\$tracker monitor" || true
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
# The runner owns tmux session reconciliation. Do not kill the session during
# service restarts; doing so can race with the new runner and leave the unit
# active without a monitor session.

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
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
# TTS speed/volume: env var (if set) > acc speed/volume saved value > default.
# Only bake an export when explicitly configured; never freeze a shadowing default.
${tts_speed_export}
${tts_volume_export}
if [ "\${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-}" = "125" ] && [ -s "\${CODEX_AGENT_TRACKER_STATE_DIR}/tts-volume" ]; then
  unset AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT
fi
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
# TTS speed/volume: env var (if set) > acc speed/volume saved value > default.
# Only bake an export when explicitly configured; never freeze a shadowing default.
${tts_speed_export}
${tts_volume_export}
if [ "\${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-}" = "125" ] && [ -s "${AGENT_COMMAND_CENTER_STATE_DIR}/tts-volume" ]; then
  unset AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT
fi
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

codex-agents-silent() {
  agent-command-center silent "\$@"
}

codex-agents-speed() {
  agent-command-center speed "\$@"
}

codex-agents-volume() {
  agent-command-center volume "\$@"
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

# copy_openrouter_key_to_kitty_terminal_description SOURCE_ENV TARGET_ENV —
# copy only OPENROUTER_API_KEY from Agent Command Center's local .env into the
# standalone Kitty title tool's private env file. Existing unrelated env values
# in TARGET_ENV are preserved.
copy_openrouter_key_to_kitty_terminal_description() {
  local source_env="$1"
  local target_env="$2"

  [ -f "$source_env" ] || return 0
  if ! grep -Eq '^[[:space:]]*(export[[:space:]]+)?OPENROUTER_API_KEY=' "$source_env"; then
    return 0
  fi

  run_as_target mkdir -p "$(dirname "$target_env")"
  run_as_target env \
    SOURCE_ENV="$source_env" \
    TARGET_ENV="$target_env" \
    python3 - <<'PY'
import os
from pathlib import Path

source = Path(os.environ["SOURCE_ENV"])
target = Path(os.environ["TARGET_ENV"])

key_line = ""
for raw in source.read_text(encoding="utf-8").splitlines():
    stripped = raw.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    key = stripped.split("=", 1)[0].strip()
    if key.startswith("export "):
        key = key[len("export "):].strip()
    if key == "OPENROUTER_API_KEY":
        key_line = stripped
        break

if not key_line:
    raise SystemExit(0)

lines = []
if target.exists():
    for raw in target.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
        if key.startswith("export "):
            key = key[len("export "):].strip()
        if key != "OPENROUTER_API_KEY":
            lines.append(raw)
lines.append(key_line)
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
target.chmod(0o600)
PY
  msg "Transferred OpenRouter API key to linux_kitty_terminal_description env"
}

# install_kitty_terminal_description_integration ACC_DIR — link Agent Command
# Center with the standalone Kitty terminal title repository when it is checked
# out as a sibling. Missing checkouts are tolerated so ACC remains independently
# installable.
install_kitty_terminal_description_integration() {
  local acc_dir="$1"
  local repo_dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  local target_env="$TARGET_HOME/.config/linux-kitty-terminal-description/openrouter.env"
  local source_env=""

  if [ -f "$acc_dir/.env" ]; then
    source_env="$acc_dir/.env"
  elif [ -f "$SCRIPT_DIR/.env" ]; then
    source_env="$SCRIPT_DIR/.env"
  fi

  if [ -n "$source_env" ]; then
    copy_openrouter_key_to_kitty_terminal_description "$source_env" "$target_env"
  fi

  if [ -x "$repo_dir/install.sh" ]; then
    msg "Installing linked linux_kitty_terminal_description repository"
    run_as_target bash "$repo_dir/install.sh"
  else
    msg "linux_kitty_terminal_description repo not found at '$repo_dir'; skipping linked title installer"
  fi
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

# configure_claude_notifications — Install the Claude TTS notification scripts,
#   the AGENTS.md loader, and wire the SessionStart/Stop hooks into the target's
#   ~/.claude/settings.json.  notify_agent.py keeps start/finish announcements
#   identical to the Codex/Local/Kilo runtimes, while load_project_agents.py
#   injects each project's AGENTS.md at session start so Claude Code shares the
#   single source of truth Codex already reads (no per-project CLAUDE.md or
#   symlink needed).  The settings merge is idempotent and preserves unrelated
#   keys and any hooks the user added themselves.  The bottom status bar lives in
#   the standalone claude_code_status_bar repository, configured by
#   linux_programming_setup.
configure_claude_notifications() {
  local scripts_source="${AGENT_SCRIPTS_DIR:-${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}}/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi
  local claude_dir="$TARGET_HOME/.claude"
  local notify_script="$claude_dir/notify_agent.py"
  local agents_script="$claude_dir/load_project_agents.py"
  local settings_file="$claude_dir/settings.json"

  run_as_target mkdir -p "$claude_dir"
  run_as_target install -D -m 0755 "$scripts_source/notify_agent.py" "$notify_script"
  run_as_target install -D -m 0755 "$scripts_source/load_project_agents.py" "$agents_script"

  run_as_target env \
    CLAUDE_SETTINGS_FILE="$settings_file" \
    CLAUDE_NOTIFY_SCRIPT="$notify_script" \
    CLAUDE_AGENTS_SCRIPT="$agents_script" \
    python3 - <<'PY'
import json
import os
from pathlib import Path

settings_file = Path(os.environ["CLAUDE_SETTINGS_FILE"])
notify_cmd = f"python3 {os.environ['CLAUDE_NOTIFY_SCRIPT']}"
agents_cmd = f"python3 {os.environ['CLAUDE_AGENTS_SCRIPT']}"

try:
    settings = json.loads(settings_file.read_text())
    if not isinstance(settings, dict):
        settings = {}
except Exception:
    settings = {}

hooks = settings.setdefault("hooks", {})


def ensure_command(event, command, matcher=""):
    """Ensure one ``matcher`` entry under ``event`` carries ``command`` once.

    Existing entries (including user-added hooks for other commands) are kept;
    the command is only appended if no entry already runs it, so re-running the
    installer never duplicates a hook. ``matcher`` selects/creates the entry the
    command is attached to (defaults to "", i.e. all events for the type).
    """
    entries = hooks.setdefault(event, [])
    if not isinstance(entries, list):
        entries = []
        hooks[event] = entries
    for entry in entries:
        for hook in entry.get("hooks", []):
            if hook.get("command") == command:
                return
    for entry in entries:
        if entry.get("matcher", "") == matcher:
            entry.setdefault("hooks", []).append({"type": "command", "command": command})
            return
    entries.append({"matcher": matcher, "hooks": [{"type": "command", "command": command}]})


ensure_command("SessionStart", notify_cmd)
ensure_command("SessionStart", agents_cmd)
ensure_command("Stop", notify_cmd)
# Claude Code's dedicated "needs your attention" signal — permission prompts,
# 60s idle waits and MCP elicitation dialogs. Fires while a turn is paused
# waiting on the human, which the Stop hook never catches.
ensure_command("Notification", notify_cmd)
# Spoken warning before destructive tool calls. Scoped to the tools whose input
# the danger detector inspects so the hook is not invoked on every tool call.
ensure_command("PreToolUse", notify_cmd, matcher="Bash|Write|Edit|NotebookEdit")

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
