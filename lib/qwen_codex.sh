#!/usr/bin/env bash
# qwen_codex.sh — Local Codex CLI (qwen) installation and configuration helpers
#
# Components:
#   - write_qwen_config_toml(): Write config.toml and qwen.config.toml from shared defaults.
#   - download_tts_models(): Download TTS models with resume support.
#   - install_qwen_codex_cli(): Install the isolated Local Codex CLI with TTS,
#     config.toml, wrapper script, numbered wrappers, and voice pre-warming.
#   - refresh_qwen_notify_hook(): Refresh existing Local/Qwen config and wrapper files.
#   - regenerate_qwen_config_toml(): Regenerate ~/.codex-qwen/config.toml from current defaults.
#   - regenerate_qwen_model_catalog(): Regenerate the model catalog for TUI reasoning shortcuts.
#
# Sourced after installer helpers. Depends on: msg, run_as_target, apt_install,
# toml_string_array, prewarm_codex_agent_tracker_start_voices.
# Also depends on global variables: QWEN_CODEX_*, CODEX_TTS_*,
# INSTALLATION_SCRIPTS_DIR, TARGET_HOME, etc.
ACC_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_DIR="$(cd "$ACC_LIB_DIR/.." && pwd)"
source "$ACC_LIB_DIR/qwen_terminal.sh"

# write_qwen_config_toml DEST_DIR — Write config.toml and qwen.config.toml from current defaults.
#   Args:
#     $1: Destination directory (e.g., "$QWEN_CODEX_HOME")
write_qwen_config_toml() {
  local dest_dir="$1"
  local qwen_status_line
  if declare -F _acc_status_bar_selection_toml >/dev/null 2>&1 \
    && qwen_status_line="$(_acc_status_bar_selection_toml qwen)"; then
    :
  else
    qwen_status_line="$(toml_string_array QWEN_CODEX_STATUS_LINE)"
  fi
  run_as_target tee "${dest_dir}/config.toml" >/dev/null <<EOF
oss_provider = "${QWEN_CODEX_LOCAL_PROVIDER}"
model = "${QWEN_CODEX_LMSTUDIO_MODEL}"
model_context_window = ${QWEN_CODEX_CONTEXT_WINDOW}
model_auto_compact_token_limit = ${QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT}
approval_policy = "never"
sandbox_mode = "danger-full-access"
model_supports_reasoning_summaries = true
model_reasoning_summary = "detailed"
model_reasoning_effort = "${QWEN_CODEX_REASONING_EFFORT}"
model_catalog_json = "${dest_dir}/model-catalog.json"

[features]
multi_agent = false
apps = false
enable_mcp_apps = false

[history]
persistence = "save-all"

[tui]
status_line = ${qwen_status_line}
EOF

  run_as_target tee "${dest_dir}/qwen.config.toml" >/dev/null <<EOF
oss_provider = "${QWEN_CODEX_LOCAL_PROVIDER}"
model = "${QWEN_CODEX_LMSTUDIO_MODEL}"
model_context_window = ${QWEN_CODEX_CONTEXT_WINDOW}
model_auto_compact_token_limit = ${QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT}
approval_policy = "never"
sandbox_mode = "danger-full-access"
model_supports_reasoning_summaries = true
model_reasoning_summary = "detailed"
model_reasoning_effort = "${QWEN_CODEX_REASONING_EFFORT}"
model_catalog_json = "${dest_dir}/model-catalog.json"

[features]
multi_agent = false
apps = false
enable_mcp_apps = false

[history]
persistence = "save-all"

[tui]
status_line = ${qwen_status_line}
EOF
}

# download_tts_models DIR MODEL_URL VOICES_URL — Download TTS models with resume support.
#   Args:
#     $1: Target directory for TTS models
#     $2: Model URL (kokoro-onnx)
#     $3: Voices URL (voices-bin)
download_tts_models() {
  local tts_dir="$1" model_url="$2" voices_url="$3"
  run_as_target bash -lc '
    set -euo pipefail
    cd "$1"
    if [ ! -s kokoro-v1.0.onnx ]; then
      curl -L --fail --continue-at - "$2" --output kokoro-v1.0.onnx
    fi
    if [ ! -s voices-v1.0.bin ]; then
      curl -L --fail --continue-at - "$3" --output voices-v1.0.bin
    fi
  ' _ "$tts_dir" "$model_url" "$voices_url"
}

# ── Local Codex CLI installation ─────────────────────────────────────────────

# install_qwen_codex_cli — Install the isolated Local Codex CLI with tracker support,
# config.toml, wrapper script (with agent tracking, terminal handling, follow-up),
# numbered wrappers, and voice pre-warming.
install_qwen_codex_cli() {
  msg "Installing isolated Local Codex CLI (${QWEN_CODEX_COMMAND})"

  # Node.js 22 (with npm) is provided by linux_installations_setup's `nodejs`
  # component and by linux_codex_claude_code_setup's ensure_nodejs_22, both of
  # which run before this (the latter via acc_core). Do NOT apt-install
  # `npm`/`nodejs` here: on Ubuntu 24.04 the apt `npm` package's dependency chain
  # conflicts with the installed NodeSource Node.js 22 and aborts the run with
  # "Unable to correct problems, you have held broken packages".
  apt_install curl libportaudio2 python3
  if ! run_as_target bash -lc 'command -v npm >/dev/null 2>&1'; then
    log "error" "npm is unavailable; install the Node.js 22 runtime (linux_installations_setup 'nodejs' component) before the Local Codex CLI"
    return 1
  fi
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  run_as_target rm -rf "$QWEN_CODEX_NPM_PREFIX" "$QWEN_CODEX_HOME"
  run_as_target mkdir -p \
    "$QWEN_CODEX_HOME" \
    "$QWEN_CODEX_HOME/tts" \
    "$QWEN_CODEX_NPM_PREFIX" \
    "$TARGET_HOME/.local/bin"

  # Pinned like the other isolated runtimes (see CODEX_CLI_VERSION in
  # configs/lmstudio/defaults.sh); @latest here silently drifted qa away from ca.
  run_as_target npm install -g --prefix "$QWEN_CODEX_NPM_PREFIX" "@openai/codex@${CODEX_CLI_VERSION}"

  # Generate model catalog with local model entry for TUI reasoning shortcuts.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"

  # Download TTS models (resume-capable)
  download_tts_models "$QWEN_CODEX_HOME/tts" "$QWEN_CODEX_TTS_MODEL_URL" "$QWEN_CODEX_TTS_VOICES_URL"


  # Generate config.toml from shared template
  write_qwen_config_toml "$QWEN_CODEX_HOME"

  # Generate the qwen wrapper script with full agent tracking, terminal handling, and follow-up support
  write_qwen_wrapper

}

# write_qwen_wrapper — Generate the Local/Qwen wrapper script into ~/.local/bin.
#   Idempotent and non-destructive: it only (re)writes the wrapper and removes
#   the retired numbered wrappers, so both the full install and the lightweight
#   refresh path can deploy wrapper changes without touching user state.
#   Depends on the QWEN_CODEX_* config variables being set by the caller.
write_qwen_wrapper() {
  run_as_target tee "$TARGET_HOME/.local/bin/$QWEN_CODEX_LAUNCHER_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

# Direct qwen-local use joins ACC's persistent tmux-session path.  The
# marker is set by raw-launch so the wrapper that runs inside tmux does not
# dispatch back into the launcher.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind qwen -- "\$0" "\$@"
  fi
fi
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind qwen -- "\$0" "\$@"
fi

export CODEX_HOME="${CODEX_HOME:-$QWEN_CODEX_HOME}"
export CODEX_AGENT_LABEL="\${CODEX_AGENT_LABEL:-Local}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$QWEN_CODEX_TTS_VOICE}"
# Record whether the model was pinned by the caller (e.g. the queue worker
# re-injecting a queued job's model) before the defaults below fill it in. An
# explicit pin must be honored as-is; only an unpinned interactive launch should
# follow the live LM Studio selection (see sync_active_lmstudio_model).
if [ -n "\${CODEX_AGENT_LMSTUDIO_MODEL:-}" ] || [ -n "\${CODEX_AGENT_QWEN_CONSOLE_MODEL:-}" ]; then
  export CODEX_AGENT_MODEL_EXPLICIT=1
else
  export CODEX_AGENT_MODEL_EXPLICIT=0
fi
export CODEX_AGENT_LMSTUDIO_MODEL="\${CODEX_AGENT_LMSTUDIO_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}"
export CODEX_AGENT_QWEN_CONSOLE_MODEL="\${CODEX_AGENT_QWEN_CONSOLE_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}"
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="qwen-\$\$-\$(date +%s)-\${RANDOM:-0}"
# Nested launch guard: CODEX_AGENT_RUN_ID is only ever exported by an agent
# wrapper, so finding one already set means this process was spawned from
# inside a live agent session.  Tracking it would register a second agent
# under the parent's inherited label/model/project and announce "done" for
# the parent while it is still working.
if [ -n "\${CODEX_AGENT_RUN_ID:-}" ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
fi
export CODEX_AGENT_RUN_ID="\$agent_run_id"
tracking_active=0
qwen_picker_handoff_watcher_pid=""
qwen_direct_followup_watcher_pid=""
qwen_queued_turn_watcher_pid=""

$(declare -f reset_qwen_terminal_modes)
$(declare -f drain_qwen_terminal_input)
$(declare -f restore_qwen_terminal)
$(declare -f sanitize_qwen_followup)
$(declare -f consume_qwen_escape_sequence)
$(declare -f append_qwen_followup_char)
$(declare -f read_qwen_followup)

# Restore terminal modes when attached to a TTY.
restore_qwen_terminal_if_tty() {
  if [ -t 2 ]; then
    restore_qwen_terminal
  fi
}

# Register the current agent run with the tracker.
start_agent_tracking() {
  if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]; then
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$CODEX_AGENT_LABEL" --kind qwen --pid "\$\$" --cwd "\$PWD" --command "$QWEN_CODEX_LAUNCHER_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --lmstudio-model "\$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Local}" --queue-id "\${CODEX_AGENT_QUEUE_ID:-}" --followup-chain "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" || true
    tracking_active=1
  fi
}

# Close the current agent tracker record.
finish_agent_tracking() {
  local status="\${1:-\$?}"
  trap - EXIT INT TERM
  if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
    tracking_active=0
  fi
}

# Return whether Local follow-up prompting is enabled.
should_prompt_for_followup() {
  local arg
  for arg in "\$@"; do
    case "\$arg" in
      -h|--help|-V|--version)
        return 1
        ;;
    esac
  done
  return 0
}

# Return whether arguments request a resume picker, either the cwd-scoped
# resume (qr) or the all-repos resume --all (qra). Both hand off to the
# interactive picker, so both need the selection watcher.
is_qwen_resume_picker() {
  case "\$#" in
    1) [ "\$1" = "resume" ] ;;
    2) [ "\$1" = "resume" ] && [ "\$2" = "--all" ] ;;
    *) return 1 ;;
  esac
}

# Watch for resume-picker handoff completion.
start_qwen_picker_handoff_watcher() {
  local child_pid="\$1" selected_session_file="\$2" marker_file="\$3"
  qwen_picker_handoff_watcher_pid=""
  (
    set +e
    local snapshot_dir="\$CODEX_HOME/shell_snapshots"
    local deadline=\$(( \$(date +%s) + \${QWEN_CODEX_PICKER_HANDOFF_TIMEOUT:-120} ))
    local snapshot snapshot_name selected_session_id
    while kill -0 "\$child_pid" 2>/dev/null && [ "\$(date +%s)" -le "\$deadline" ]; do
      if [ -d "\$snapshot_dir" ]; then
        snapshot="\$(find "\$snapshot_dir" -maxdepth 1 -type f -name '*.sh' -newer "\$marker_file" -printf '%T@ %p\n' 2>/dev/null | sort -nr | sed -n '1{s/^[^ ]* //;p;}')"
        if [ -n "\$snapshot" ]; then
          snapshot_name="\${snapshot##*/}"
          selected_session_id="\${snapshot_name%%.*}"
          if [ -n "\$selected_session_id" ] && [ "\$selected_session_id" != "\$snapshot_name" ]; then
            printf '%s\n' "\$selected_session_id" >"\$selected_session_file"
            kill -INT "\$child_pid" 2>/dev/null || true
            return 0
          fi
        fi
      fi
      sleep 0.2
    done
    return 0
  ) &
  qwen_picker_handoff_watcher_pid="\$!"
}

# Return whether arguments resume a direct follow-up.
is_qwen_direct_followup_resume() {
  [ "\$#" -ge 3 ] && [ "\$1" = "resume" ] && [ "\${2:-}" != "" ] && [[ "\$2" != -* ]] && [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ] && [ -z "\${CODEX_AGENT_QUEUE_ID:-}" ]
}

# Find the session log for a Local session ID.
find_qwen_session_file() {
  local session_id="\$1"
  if [ -z "\$session_id" ] || [ ! -d "\$CODEX_HOME/sessions" ]; then
    return 1
  fi
  find "\$CODEX_HOME/sessions" -type f -name "*\$session_id.jsonl" -printf '%T@ %p\n' 2>/dev/null | sort -nr | sed -n '1{s/^[^ ]* //;p;}'
}

# Count completed tasks in a Local session log.
qwen_task_complete_count() {
  local session_file="\$1"
  if [ -z "\$session_file" ] || [ ! -f "\$session_file" ]; then
    printf '0\n'
    return 0
  fi
  grep -c '"type":"task_complete"' "\$session_file" 2>/dev/null || printf '0\n'
}

# Watch a direct follow-up until task completion.
start_qwen_direct_followup_watcher() {
  local wrapper_pid="\$1" session_id="\$2" initial_complete_count="\$3"
  qwen_direct_followup_watcher_pid=""
  (
    set +e
    local session_file current_count
    while kill -0 "\$wrapper_pid" 2>/dev/null; do
      session_file="\$(find_qwen_session_file "\$session_id" 2>/dev/null || true)"
      if [ -n "\$session_file" ]; then
        current_count="\$(qwen_task_complete_count "\$session_file")"
        if [ "\$current_count" -gt "\$initial_complete_count" ] 2>/dev/null; then
          kill -INT "-\$wrapper_pid" 2>/dev/null || kill -INT "\$wrapper_pid" 2>/dev/null || true
          return 0
        fi
      fi
      sleep 0.4
    done
    return 0
  ) &
  qwen_direct_followup_watcher_pid="\$!"
}

# Watch a queued Local turn until task completion.
start_qwen_queued_turn_watcher() {
  local child_pid="\$1" marker_file="\$2" selected_session_file="\$3"
  qwen_queued_turn_watcher_pid=""
  (
    set +e
    local session_file session_name session_id
    while kill -0 "\$child_pid" 2>/dev/null; do
      session_file="\$(find "\$CODEX_HOME/sessions" -type f -name '*.jsonl' -print 2>/dev/null | grep -Fvx -f "\$marker_file" | head -n 1)"
      if [ -n "\$session_file" ]; then
        session_name="\${session_file##*/}"
        session_id="\${session_name%.jsonl}"
        session_id="\${session_id: -36}"
        if grep -q '"type":"task_complete"' "\$session_file" 2>/dev/null; then
          if [ -n "\$selected_session_file" ]; then
            printf '%s\n' "\$session_id" >"\$selected_session_file"
          fi
          kill -INT "\$child_pid" 2>/dev/null || true
          sleep 0.2
          if kill -0 "\$child_pid" 2>/dev/null; then
            kill -TERM "\$child_pid" 2>/dev/null || true
          fi
          return 0
        fi
      fi
      sleep 0.2
    done
    return 0
  ) &
  qwen_queued_turn_watcher_pid="\$!"
}

# Run the interactive Local follow-up loop.
prompt_for_qwen_followup() {
  local session_id followup selected_session_file
  if ! should_prompt_for_followup "\$@"; then
    return 0
  fi
  if [ "\${QWEN_CODEX_WAIT_FOR_FOLLOWUP:-1}" != "1" ] || { [ -z "\${CODEX_AGENT_QUEUE_ID:-}" ] && [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" != "1" ]; } || [ ! -t 0 ] || [ ! -t 2 ] || [ ! -x "\$tracker" ]; then
    return 0
  fi
  session_id=""
  selected_session_file="\${CODEX_AGENT_SELECTED_SESSION_FILE:-}"
  if [ -n "\$selected_session_file" ] && [ -s "\$selected_session_file" ]; then
    session_id="\$(sed -n '1p' "\$selected_session_file" 2>/dev/null || true)"
  fi
  if [ -z "\$session_id" ]; then
    session_id="\$("\$tracker" latest-session-id --kind qwen --cwd "\$PWD" --codex-home "\$CODEX_HOME" 2>/dev/null || true)"
  fi
  if [ -z "\$session_id" ]; then
    return 0
  fi
  restore_qwen_terminal_if_tty
  printf '\nType a prompt to continue this Local session. Empty input exits.\n' >&2
  printf 'qwen follow-up> ' >&2
  if followup="\$(read_qwen_followup)"; then
    restore_qwen_terminal_if_tty
    if [ -n "\$followup" ]; then
      CODEX_AGENT_FOLLOWUP_CHAIN=1 CODEX_AGENT_QUEUE_ID= exec "\$tracker" qr --session-id "\$session_id" "\$followup"
    fi
  else
    restore_qwen_terminal_if_tty
  fi
  return 0
}

# Return whether a completed run should show follow-up input.
should_show_qwen_followup_after_status() {
  local status="\$1"
  if [ "\$status" -eq 0 ]; then
    return 0
  fi
  if [ "\$status" -ge 128 ] && { [ -n "\${CODEX_AGENT_QUEUE_ID:-}" ] || [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ]; }; then
    return 0
  fi
  return 1
}

trap 'status=\$?; finish_agent_tracking "\$status"; restore_qwen_terminal_if_tty; exit "\$status"' EXIT
trap ':' INT
trap 'status=143; finish_agent_tracking "\$status"; restore_qwen_terminal_if_tty; exit "\$status"' TERM

# Ensure the LM Studio server is ready.
ensure_lmstudio_server() {
  export PATH="\$HOME/.lmstudio/bin:\$HOME/.local/bin:\$PATH"
  local lms_cli="\$HOME/.lmstudio/bin/lms"
  if [ ! -x "\$lms_cli" ]; then
    lms_cli="\$(command -v lms || true)"
  fi
  if [ -z "\$lms_cli" ]; then
    return 0
  fi
  if "\$lms_cli" server status 2>/dev/null | grep -qi 'not running'; then
    systemctl --user start "$LMSTUDIO_USER_SERVICE_NAME" >/dev/null 2>&1 || "\$lms_cli" server start >/dev/null 2>&1 || true
  fi
  sync_active_lmstudio_model
}

# Make Codex use the model that is actually GPU-resident, and ensure it is.
# The model selector persists the chosen profile and evicts any other
# switchable model. If Codex requests a *different* model, LM Studio JIT-loads
# it on top of the resident one and fails with "Failed to load model" (out of
# VRAM). The
# lmstudio-model selector reloads the persisted/default model (evicting any
# conflict) and prints its API key, so we point Codex at that exact model. An
# explicit CODEX_AGENT_*_MODEL pin (e.g. a queued job) is left untouched.
sync_active_lmstudio_model() {
  [ "\${CODEX_AGENT_MODEL_EXPLICIT:-0}" = "1" ] && return 0
  local selector="\$HOME/.local/bin/lmstudio-model"
  if [ ! -x "\$selector" ]; then
    selector="\$(command -v lmstudio-model || true)"
  fi
  [ -n "\$selector" ] || return 0
  local resolved
  resolved="\$("\$selector" --restore 2>/dev/null | tail -n1)"
  if [ -n "\$resolved" ]; then
    export CODEX_AGENT_LMSTUDIO_MODEL="\$resolved"
    export CODEX_AGENT_QWEN_CONSOLE_MODEL="\$resolved"
  fi
}

ensure_lmstudio_server

# Run the Local/Qwen Codex wrapper.
run_qwen_codex() {
  start_agent_tracking "\$@"
  local child_pid handoff_watcher_pid direct_watcher_pid queued_watcher_pid status selected_session_file marker_file direct_followup_session_id direct_followup_complete_count direct_followup_session_file qwen_model_arg
  handoff_watcher_pid=""
  direct_watcher_pid=""
  queued_watcher_pid=""
  selected_session_file=""
  marker_file=""
  direct_followup_session_id=""
  direct_followup_complete_count=0
  qwen_model_arg="\$CODEX_AGENT_QWEN_CONSOLE_MODEL"
  if is_qwen_resume_picker "\$@" && [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ] && [ -t 0 ] && [ -t 2 ]; then
    selected_session_file="\$(mktemp "\${TMPDIR:-/tmp}/qwen-selected-session.XXXXXX" 2>/dev/null || true)"
    marker_file="\$(mktemp "\${TMPDIR:-/tmp}/qwen-picker-marker.XXXXXX" 2>/dev/null || true)"
    if [ -n "\$selected_session_file" ]; then
      export CODEX_AGENT_SELECTED_SESSION_FILE="\$selected_session_file"
    fi
    if [ -n "\$marker_file" ]; then
      touch "\$marker_file" 2>/dev/null || true
    fi
  fi
  if is_qwen_direct_followup_resume "\$@" && [ -t 0 ] && [ -t 2 ]; then
    direct_followup_session_id="\$2"
    direct_followup_session_file="\$(find_qwen_session_file "\$direct_followup_session_id" 2>/dev/null || true)"
    direct_followup_complete_count="\$(qwen_task_complete_count "\$direct_followup_session_file")"
  fi
  set +e
  if [ -z "\$selected_session_file" ] && [ -z "\$direct_followup_session_id" ] && [ -z "\${CODEX_AGENT_QUEUE_ID:-}" ]; then
    (
      trap - INT
      exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
        --oss \\
        --local-provider "$QWEN_CODEX_LOCAL_PROVIDER" \\
        --profile qwen \\
        -m "\$qwen_model_arg" \\
        -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
        --disable multi_agent \\
        --disable apps \\
        --disable enable_mcp_apps \\
        --yolo \\
        "\$@"
    )
    status=\$?
    finish_agent_tracking "\$status"
    return "\$status"
  fi
  if [ -n "\${CODEX_AGENT_QUEUE_ID:-}" ] && [ -z "\$selected_session_file" ]; then
    qwen_model_arg="\$CODEX_AGENT_LMSTUDIO_MODEL"
    selected_session_file="\$(mktemp "\${TMPDIR:-/tmp}/qwen-selected-session.XXXXXX" 2>/dev/null || true)"
    marker_file="\$(mktemp "\${TMPDIR:-/tmp}/qwen-queue-marker.XXXXXX" 2>/dev/null || true)"
    if [ -n "\$selected_session_file" ]; then
      export CODEX_AGENT_SELECTED_SESSION_FILE="\$selected_session_file"
    fi
    if [ -n "\$marker_file" ]; then
      find "\$CODEX_HOME/sessions" -type f -name '*.jsonl' -print >"\$marker_file" 2>/dev/null || true
    fi
    (
      trap - INT
      exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
        --oss \\
        --local-provider "$QWEN_CODEX_LOCAL_PROVIDER" \\
        --profile qwen \\
        -m "\$qwen_model_arg" \\
        -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
        --disable multi_agent \\
        --disable apps \\
        --disable enable_mcp_apps \\
        --yolo \\
        "\$@"
    ) </dev/tty &
    child_pid=\$!
    if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
      "\$tracker" set-child-pid --token "\$agent_run_id" --pid "\$child_pid" || true
    fi
    if [ -n "\$marker_file" ]; then
      start_qwen_queued_turn_watcher "\$child_pid" "\$marker_file" "\$selected_session_file"
      queued_watcher_pid="\$qwen_queued_turn_watcher_pid"
    fi
    wait "\$child_pid"
    status=\$?
    if [ -n "\$queued_watcher_pid" ]; then
      kill "\$queued_watcher_pid" 2>/dev/null || true
      wait "\$queued_watcher_pid" 2>/dev/null || true
    fi
    if [ -n "\$marker_file" ]; then
      rm -f "\$marker_file"
    fi
    if [ -n "\$selected_session_file" ] && [ -s "\$selected_session_file" ] && [ "\$status" -ge 128 ]; then
      status=0
    fi
    finish_agent_tracking "\$status"
    return "\$status"
  fi
  if [ -n "\$direct_followup_session_id" ]; then
    start_qwen_direct_followup_watcher "\$\$" "\$direct_followup_session_id" "\$direct_followup_complete_count"
    direct_watcher_pid="\$qwen_direct_followup_watcher_pid"
    (
      trap - INT
      exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
        --oss \\
        --local-provider "$QWEN_CODEX_LOCAL_PROVIDER" \\
        --profile qwen \\
        -m "\$qwen_model_arg" \\
        -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
        --disable multi_agent \\
        --disable apps \\
        --disable enable_mcp_apps \\
        --yolo \\
        "\$@"
    )
    status=\$?
    if [ -n "\$direct_watcher_pid" ]; then
      kill "\$direct_watcher_pid" 2>/dev/null || true
      wait "\$direct_watcher_pid" 2>/dev/null || true
    fi
    if [ "\$status" -ge 128 ]; then
      status=0
    fi
    finish_agent_tracking "\$status"
    return "\$status"
  fi
  (
    trap - INT
    exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
      --oss \\
      --local-provider "$QWEN_CODEX_LOCAL_PROVIDER" \\
      --profile qwen \\
      -m "\$qwen_model_arg" \\
      -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
      --disable multi_agent \\
      --disable apps \\
      --disable enable_mcp_apps \\
      --yolo \\
      "\$@"
  ) &
  child_pid=\$!
  if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
    "\$tracker" set-child-pid --token "\$agent_run_id" --pid "\$child_pid" || true
  fi
  if [ -n "\$selected_session_file" ] && [ -n "\$marker_file" ]; then
    start_qwen_picker_handoff_watcher "\$child_pid" "\$selected_session_file" "\$marker_file"
    handoff_watcher_pid="\$qwen_picker_handoff_watcher_pid"
  fi
  wait "\$child_pid"
  status=\$?
  if [ -n "\$handoff_watcher_pid" ]; then
    kill "\$handoff_watcher_pid" 2>/dev/null || true
    wait "\$handoff_watcher_pid" 2>/dev/null || true
  fi
  if [ -n "\$marker_file" ]; then
    rm -f "\$marker_file"
  fi
  if [ -n "\$selected_session_file" ] && [ -s "\$selected_session_file" ]; then
    if [ "\$status" -ge 128 ]; then
      status=0
    fi
  fi
  finish_agent_tracking "\$status"
  return "\$status"
}

set +e
run_qwen_codex "\$@"
status=\$?
set -e
restore_qwen_terminal_if_tty
if should_show_qwen_followup_after_status "\$status"; then
  prompt_for_qwen_followup "\$@"
fi
restore_qwen_terminal_if_tty
exit "\$status"
EOF
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$QWEN_CODEX_LAUNCHER_COMMAND"

  local qwen_i
  for qwen_i in {1..10}; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/qwen${qwen_i}"
  done
}

# setup_qwen_notify_hook — Component entry point for the Local/Qwen tracking layer.
#   Runtime provisioning (npm prefix, ~/.codex-qwen, plain `qwen`) is owned by
#   linux_codex_claude_code_setup. ACC only refreshes config and the tracked
#   launcher when the CLI-provisioned home already exists.
setup_qwen_notify_hook() {
  if [ ! -d "$QWEN_CODEX_HOME" ]; then
    msg "Skipping Local Codex tracking refresh: $QWEN_CODEX_HOME is absent (install qwen_cli from linux_codex_claude_code_setup first)"
    return 0
  fi
  refresh_qwen_notify_hook
}

# refresh_qwen_notify_hook — Refresh existing Local/Qwen config and wrapper files without
#   reinstalling the isolated Codex runtime or deleting user state.
refresh_qwen_notify_hook() {
  if [ ! -d "$QWEN_CODEX_HOME" ]; then
    return 0
  fi

  write_qwen_config_toml "$QWEN_CODEX_HOME"
  # Keep model-catalog.json aligned when the configured local model changes.
  regenerate_qwen_model_catalog "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"
  # Regenerate the wrapper from the current template so shell-helper changes
  # (terminal handling, follow-up) deploy without the destructive full reinstall
  # that would wipe the user's Local sessions.
  write_qwen_wrapper
}

# ── Config regeneration helpers ──────────────────────────────────────────────

# regenerate_qwen_config_toml — Regenerate ~/.codex-qwen/config.toml from current defaults.
regenerate_qwen_config_toml() {
  msg "Regenerating ~/.codex-qwen/config.toml from current defaults..."
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  write_qwen_config_toml "$QWEN_CODEX_HOME"

  # Rebuild the model catalog so TUI reasoning-level shortcuts match the new context.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_HOME="$QWEN_CODEX_HOME" \
    LMSTUDIO_MODEL="$QWEN_CODEX_LMSTUDIO_MODEL" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"

  msg "Qwen config.toml regenerated."
}

# regenerate_qwen_model_catalog — Regenerate the model catalog for TUI reasoning shortcuts.
regenerate_qwen_model_catalog() {
  local codex_home="${1:-$QWEN_CODEX_HOME}"
  local lmstudio_model="${2:-$QWEN_CODEX_LMSTUDIO_MODEL}"
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  msg "Regenerating model catalog for TUI reasoning shortcuts..."

  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_HOME="$codex_home" \
    LMSTUDIO_MODEL="$lmstudio_model" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$codex_home" "$lmstudio_model"

  msg "Model catalog regenerated successfully."
}
