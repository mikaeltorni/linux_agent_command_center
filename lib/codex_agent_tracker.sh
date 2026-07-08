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

# configure_codex_agent_tracker — Install and configure the agent command center.
#   Sets up:
#     - codex-agent-tracker binary (from scripts/)
#     - agent-command-center binary (from scripts/)
#     - lmstudio-log-runner wrapper script
#     - tmux runner script with monitor/queue-worker/lmstudio/shell windows
#     - systemd user services for both tracker and command center
#     - Shell helpers: ca/cca/cla, cr/ccr/clr, cra/ccra/clra, cac/ccc/clac, qa/qr/qra/qac, fr, acc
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
  local safe_action_script="$bin_dir/safe-system-action"

  # Kitty remote-control enablement is owned by linux_kitty_terminal_description
  # and applied by its installer, which ACC runs via
  # install_kitty_terminal_description_integration below. ACC no longer edits the
  # Kitty config directly.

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
  # opencode (sst) launcher family: oca launches, ocr resumes the last session,
  # ocac runs commit-mode. opencode is not a Codex instance, so these bypass the
  # Codex tracker routing and drive the opencode binary directly, sharing only
  # the ACC env file (default model + reasoning variant). They always pass --auto
  # (opencode's yolo mode: auto-approve permissions not explicitly denied).
  # Provider auth is left to `opencode auth login`; no API key is managed here.
  local opencode_command="${OPENCODE_COMMAND:-opencode}"
  local opencode_model="${OPENCODE_MODEL:-opencode-go/glm-5.2}"
  # glm-5.2 exposes exactly these reasoning variants: default, high, max.
  local opencode_variant="${OPENCODE_VARIANT:-high}"
  local service_file="$systemd_dir/$CODEX_AGENT_TRACKER_SERVICE_NAME"
  local command_center_service_file="$systemd_dir/$AGENT_COMMAND_CENTER_SERVICE_NAME"

  run_as_target mkdir -p "$bin_dir" "$config_dir" "$systemd_dir" "$AGENT_COMMAND_CENTER_STATE_DIR"

  # The agent-tts engine owns the speed/volume tunables (resolved as: ATTS_*
  # env > saved `agent-tts speed`/`volume` value > built-in default). Only bake
  # an explicit operator override into the generated shells; never freeze a
  # default, which would shadow the saved values. Honor the legacy
  # AGENT_COMMAND_CENTER_TTS_* names so existing defaults.sh files keep working.
  local tts_speed_value="${ATTS_SPEED:-${AGENT_COMMAND_CENTER_TTS_SPEED:-}}"
  local tts_volume_value="${ATTS_VOLUME_PERCENT:-${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-}}"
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
  run_as_target install -D -m 0755 "$scripts_source/codex-agent-tracker" "$tracker_script"
  if [[ -f "${ISC_COMPONENT_LIB_DIR:-}/safe_system_action.sh" ]]; then
    run_as_target install -D -m 0755 "$ISC_COMPONENT_LIB_DIR/safe_system_action.sh" "$safe_action_script"
  else
    msg "ERROR: refusing to install shutdown support without safe_system_action.sh"
    return 1
  fi
  run_as_target install -D -m 0755 "$scripts_source/agent-command-center" "$command_center_script"
  run_as_target install -D -m 0644 "$scripts_source/agent_command_center_activation.py" "$bin_dir/agent_command_center_activation.py"
  run_as_target install -D -m 0644 "$scripts_source/agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_logging_utils.py" "$bin_dir/acc_logging_utils.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_project_context.py" "$bin_dir/tracker_project_context.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_formatting.py" "$bin_dir/tracker_formatting.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_research.py" "$bin_dir/tracker_research.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0644 "$scripts_source/tracker_phrase_automation.py" "$bin_dir/tracker_phrase_automation.py"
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
  local lmstudio_defaults="${LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}/configs/lmstudio/defaults.sh"
  if [ -f "$lmstudio_defaults" ]; then
    lmstudio_bin_dir="$(HOME="$TARGET_HOME" bash -c '. "$1" >/dev/null 2>&1; printf "%s" "${LMSTUDIO_BIN_DIR:-$HOME/.lmstudio/bin}"' _ "$lmstudio_defaults")"
  fi

  # LM Studio log runner — streams model logs to the tracker
  run_as_target tee "$lmstudio_log_runner" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

tracker="${tracker_script}"
export PATH="${lmstudio_bin_dir}:$TARGET_HOME/.local/bin:\$PATH"
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
log_dir="\$CODEX_AGENT_TRACKER_STATE_DIR/.log"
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

session="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
tracker="${tracker_script}"
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export CODEX_AGENT_TRACKER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR}"
export AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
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

  # Shell helper commands include Grok's distinct g-prefixed family.
  # All-repos resume pickers: cra, ccra, clra, qra, gra
  # Commit-mode aliases: cac, ccc, clac, qac, gac
  for command_name in ca cca cla qa ga oa na cr ccr clr qr gr nr cra ccra clra qra gra ora nra fr acc cac ccc clac qac gac oac nac; do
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
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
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
    ca|cca|cla|qa|ga|oa|na)
      printf '%s prompt> ' "\$cmd" >&2
      if prompt="\$(read_agent_command_prompt)"; then
        if [ -z "\$prompt" ]; then
          exit 0
        fi
        set -- "\$prompt"
      fi
      ;;
    cr|ccr|nr)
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

  # opencode launcher family (oca / ocr / ocac). Unlike the Codex aliases above
  # these drive the opencode binary directly: oca launches a fresh session, ocr
  # resumes the most recent one (opencode --continue), and ocac is commit-mode
  # (auto-commit prompt hint via ACC_COMMIT_MODE, mirroring cac/qac). Each sources
  # the shared ACC env file so the default model and reasoning variant apply, and
  # always passes --auto (opencode yolo mode). Provider auth is left to
  # `opencode auth login`; no API key is managed here. Prompt routing: a bare
  # 'opencode [project]' treats the first positional as a project directory, so
  # 'oca hi' tried to cd into ./hi and failed. To make oca prompt-friendly like
  # the ca/qa/oa family, any non-directory positional opens the full graphical TUI
  # via 'opencode --prompt "<message>"' (the prompt is sent automatically and the
  # session stays interactive for follow-ups). The TUI does not accept --variant,
  # so when a non-default reasoning variant is requested (-xh/-max/--max for max)
  # the wrapper falls back to 'opencode run -i --variant <level>' (the only mode
  # that honors --variant). glm-5.2 exposes only the default/high/max variants.
  # A leading existing-directory positional still opens the TUI in that project.
  for command_name in oca ocr ocac; do
    run_as_target tee "$bin_dir/$command_name" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
ACC_RUNTIME_ENV_FILE="${config_dir}/env"
if [ -f "\$ACC_RUNTIME_ENV_FILE" ]; then
  . "\$ACC_RUNTIME_ENV_FILE" >/dev/null || true
fi
export OPENCODE_MODEL="\${OPENCODE_MODEL:-${opencode_model}}"
export OPENCODE_VARIANT="\${OPENCODE_VARIANT:-${opencode_variant}}"
opencode_bin="\$(command -v ${opencode_command} || printf '%s' "\$HOME/.local/bin/${opencode_command}")"
cmd="\$(basename "\$0")"

# Reasoning-variant shortcuts for glm-5.2 (default/high/max only):
#   -h (high), -xh / -max / --max (max). The TUI has no --variant flag, so when
# a non-default variant is selected the wrapper falls back to 'run -i' (the
# only mode that honors --variant). When the variant matches the default
# (or no flag is given), the full graphical TUI is used with --prompt.
# Use '--' to pass a literal flag-looking word as part of the prompt.
default_variant="\$OPENCODE_VARIANT"
variant="\$default_variant"
[ "\$variant" = "default" ] && variant=""
args=()
first_positional=""
while [ \$# -gt 0 ]; do
  case "\$1" in
    -h) variant="high"; shift;;
    -xh|-max|--max) variant="max"; shift;;
    --) shift; while [ \$# -gt 0 ]; do args+=("\$1"); [ -z "\$first_positional" ] && first_positional="\$1"; shift; done;;
    -*) args+=("\$1"); shift;;
    *) args+=("\$1"); [ -z "\$first_positional" ] && first_positional="\$1"; shift;;
  esac
done
set -- \${args[@]+"\${args[@]}"}

resume_args=()
case "\$cmd" in
  ocr) resume_args=(--continue);;
  ocac) export ACC_COMMIT_MODE=1;;
esac

# A prompt (any non-directory positional) is sent to opencode. The full
# graphical TUI is used via --prompt when the variant matches the default; when
# a non-default variant is selected, fall back to 'run -i --variant <level>'
# (the only mode that accepts --variant). Otherwise fall back to the bare TUI
# ('opencode [project]'), preserving the project-directory launch path. --auto
# (yolo mode) is always passed so the family never stalls on permission prompts.
variant_changed=false
[ "\$variant" != "\$default_variant" ] && variant_changed=true

if [ -n "\$first_positional" ] && [ ! -d "\$first_positional" ]; then
  prompt="\$*"
  if [ "\$variant_changed" = true ]; then
    # Non-default variant: use run -i (the only mode that accepts --variant).
    exec "\$opencode_bin" run -i --auto --model "\$OPENCODE_MODEL" --variant "\$variant" \${resume_args[@]+"\${resume_args[@]}"} "\$prompt"
  fi
  # Default variant: full graphical TUI with the prompt sent via --prompt.
  exec "\$opencode_bin" --auto \${resume_args[@]+"\${resume_args[@]}"} --model "\$OPENCODE_MODEL" --prompt "\$prompt"
fi
exec "\$opencode_bin" --auto \${resume_args[@]+"\${resume_args[@]}"} --model "\$OPENCODE_MODEL" "\$@"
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
# Speed/volume are owned by the agent-tts engine (ATTS_* env > saved value >
# default). Only an explicit operator override is baked here.
${tts_speed_export}
${tts_volume_export}
export AGENT_COMMAND_CENTER_MONITOR_COMMAND="tmux attach -t ${AGENT_COMMAND_CENTER_TMUX_SESSION}"
export AGENT_COMMAND_CENTER_PROGRAMMING_MD="${programming_md}"
# opencode (oca/ocr/ocac) defaults. Provider auth is handled by opencode itself
# via its own auth-login flow; no API key is managed here. (No backticks here:
# this heredoc is unquoted, so a backtick would run as command substitution.)
export OPENCODE_COMMAND="${opencode_command}"
export OPENCODE_MODEL="${opencode_model}"
export OPENCODE_VARIANT="${opencode_variant}"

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

codex-agents-goal-default() {
  agent-command-center goal-default "\$@"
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

  if [ -f "$acc_dir/.env" ]; then
    source_env="$acc_dir/.env"
  elif [ -f "$SCRIPT_DIR/.env" ]; then
    source_env="$SCRIPT_DIR/.env"
  fi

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
  local acc_dir="${AGENT_COMMAND_CENTER_DIR:-}"
  if [ -z "$acc_dir" ] || [ ! -d "$acc_dir/scripts" ]; then
    acc_dir="$SCRIPT_DIR"
  fi

  local repo_dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  ensure_linked_repository \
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
  local scripts_source="${AGENT_SCRIPTS_DIR:-${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}}/scripts"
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
