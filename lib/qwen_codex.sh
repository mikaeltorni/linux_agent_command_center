#!/usr/bin/env bash
# qwen_codex.sh — Local Codex CLI (qwen) installation and configuration helpers
#
# Components:
#   - install_codex_cli(): Install @openai/codex CLI via npm.
#   - write_qwen_config_toml(): Write config.toml and qwen.config.toml from shared defaults.
#   - install_shared_codex_skills(): Link shared Codex skills to target user homes.
#   - download_tts_models(): Download TTS models with resume support.
#   - install_qwen_codex_cli(): Install the isolated Local Codex CLI with TTS,
#     config.toml, wrapper script, numbered wrappers, and voice pre-warming.
#   - refresh_qwen_notify_hook(): Refresh an existing Local/Qwen notify hook.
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

CODEX_SHARED_SKILLS=(
  "commit"
  "init-project"
  "linux-configuration"
  "programming-guidelines"
  "refactoring"
)

# ── Shared helpers ───────────────────────────────────────────────────────────

# install_codex_cli — Install the OpenAI Codex CLI via npm.
install_codex_cli() {
  msg "Installing Codex CLI (@openai/codex)"

  if ! need_cmd npm; then
    apt_install nodejs npm
  fi

  # Install globally; ignore failures so the rest of the script can continue.
  # Without root, install into the target user's ~/.local prefix instead of
  # /usr/local so no sudo is needed (~/.local/bin is already on PATH).
  if [ "$(id -u)" -ne 0 ]; then
    if ! run_as_target npm install -g --prefix "$TARGET_HOME/.local" @openai/codex; then
      log "warn" "Failed to install codex via npm (user prefix), continuing anyway."
    fi
    return 0
  fi
  if ! NPM_CONFIG_PREFIX=/usr/local npm install -g @openai/codex; then
    if ! npm install -g @openai/codex; then
      log "warn" "Failed to install codex via npm, continuing anyway."
    fi
  fi
}

# codex_shared_skill_source SKILL — Resolve a shared Codex skill directory.
#   Args:
#     $1: Skill name to resolve from the programming_prompts skills directory.
#   Returns:
#     Prints the resolved skill directory path.
codex_shared_skill_source() {
  local skill="$1" skill_dir plugin_skill
  local candidates=()

  if [ -n "${AGENTS_SKILLS_DIR:-}" ]; then
    candidates+=("$AGENTS_SKILLS_DIR")
  fi
  if [ -n "${PROGRAMMING_PROMPTS_DIR:-}" ]; then
    candidates+=("$PROGRAMMING_PROMPTS_DIR/skills")
  fi
  if [ -n "${TARGET_HOME:-}" ]; then
    candidates+=("$TARGET_HOME/projects/programming_prompts/skills")
  fi

  # Top-level skills directories (e.g. programming_prompts/skills/refactoring).
  for skill_dir in "${candidates[@]}"; do
    if [ -f "$skill_dir/$skill/SKILL.md" ]; then
      printf '%s\n' "$skill_dir/$skill"
      return 0
    fi
  done

  # Plugin-provided skills (e.g. programming_prompts/plugins/commit-guidelines/
  # skills/commit). Search the plugins tree of each prompts root.
  local roots=()
  [ -n "${PROGRAMMING_PROMPTS_DIR:-}" ] && roots+=("$PROGRAMMING_PROMPTS_DIR")
  [ -n "${TARGET_HOME:-}" ] && roots+=("$TARGET_HOME/projects/programming_prompts")
  local root
  for root in "${roots[@]}"; do
    for plugin_skill in "$root"/plugins/*/skills/"$skill"; do
      if [ -f "$plugin_skill/SKILL.md" ]; then
        printf '%s\n' "$plugin_skill"
        return 0
      fi
    done
  done

  return 1
}

# install_shared_codex_skills — Link shared skills into Codex and Local/Qwen homes.
install_shared_codex_skills() {
  msg "Linking shared Codex skills"

  local skill source
  for skill in "${CODEX_SHARED_SKILLS[@]}"; do
    if ! source="$(codex_shared_skill_source "$skill")"; then
      msg "Shared skill source not found for '$skill'; skipping"
      continue
    fi

    run_as_target bash -lc '
      set -euo pipefail
      source_dir="$1"
      skill_name="$2"
      shift 2
      for codex_home in "$@"; do
        mkdir -p "$codex_home/skills"
        target="$codex_home/skills/$skill_name"
        if [ -e "$target" ] || [ -L "$target" ]; then
          rm -rf "$target"
        fi
        ln -s "$source_dir" "$target"
      done
    ' _ "$source" "$skill" "$TARGET_HOME/.codex" "$QWEN_CODEX_HOME"
  done
}

# write_qwen_config_toml DEST_DIR — Write config.toml and qwen.config.toml from current defaults.
#   Args:
#     $1: Destination directory (e.g., "$QWEN_CODEX_HOME")
write_qwen_config_toml() {
  local dest_dir="$1"
  local qwen_status_line
  qwen_status_line="$(toml_string_array QWEN_CODEX_STATUS_LINE)"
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
notify = ["python3", "${dest_dir}/notify_agent.py"]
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
notify = ["python3", "${dest_dir}/notify_agent.py"]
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

# install_qwen_codex_cli — Install the isolated Local Codex CLI with full TTS support,
# config.toml, wrapper script (with agent tracking, terminal handling, follow-up),
# numbered wrappers, and voice pre-warming.
install_qwen_codex_cli() {
  msg "Installing isolated Local Codex CLI (${QWEN_CODEX_COMMAND})"

  apt_install curl nodejs npm libportaudio2 python3
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"
  local notify_agent_source="$ACC_DIR/scripts/notify_agent.py"

  run_as_target rm -rf "$QWEN_CODEX_NPM_PREFIX" "$QWEN_CODEX_HOME"
  run_as_target mkdir -p \
    "$QWEN_CODEX_HOME" \
    "$QWEN_CODEX_HOME/tts" \
    "$QWEN_CODEX_NPM_PREFIX" \
    "$TARGET_HOME/.local/bin"

  run_as_target npm install -g --prefix "$QWEN_CODEX_NPM_PREFIX" @openai/codex@latest

  # Generate model catalog with local model entry for TUI reasoning shortcuts.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"

  # Download TTS models (resume-capable)
  download_tts_models "$QWEN_CODEX_HOME/tts" "$QWEN_CODEX_TTS_MODEL_URL" "$QWEN_CODEX_TTS_VOICES_URL"

  run_as_target install -D -m 0755 "$notify_agent_source" "$QWEN_CODEX_HOME/notify_agent.py"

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
  run_as_target tee "$TARGET_HOME/.local/bin/$QWEN_CODEX_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

export CODEX_HOME="${CODEX_HOME:-$QWEN_CODEX_HOME}"
export CODEX_AGENT_LABEL="\${CODEX_AGENT_LABEL:-Local}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$QWEN_CODEX_TTS_VOICE}"
export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}"
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="qwen-\$\$-\$(date +%s)-\${RANDOM:-0}"
export CODEX_AGENT_RUN_ID="\$agent_run_id"
tracking_active=0
qwen_picker_handoff_watcher_pid=""
qwen_direct_followup_watcher_pid=""
qwen_queued_turn_watcher_pid=""

# Return whether this launch should include the test/development TTS marker.
acc_test_tts_overlay_needed() {
  local joined=" \$* "
  joined="\${joined,,}"
  case "\$joined" in
    *pytest*|*" python -m unittest "*|*" python3 -m unittest "*|*" tests/"*|*" test "*|*" tests "*|*" tts"*|*" voice"*)
      return 0
      ;;
  esac
  return 1
}

# Start the test/development TTS marker without blocking the agent launch.
acc_start_test_tts_overlay_if_needed() {
  if [ -x "\$tracker" ] && acc_test_tts_overlay_needed "\$@"; then
    "\$tracker" test-tts-overlay --codex-home "\$CODEX_HOME" >/dev/null 2>&1 &
  fi
}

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
  if [ -x "\$tracker" ]; then
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$CODEX_AGENT_LABEL" --kind qwen --pid "\$\$" --cwd "\$PWD" --command "$QWEN_CODEX_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --lmstudio-model "\$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Local}" --queue-id "\${CODEX_AGENT_QUEUE_ID:-}" --followup-chain "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" || true
    acc_start_test_tts_overlay_if_needed "\$@"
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

# Return whether arguments request the full resume picker.
is_qwen_resume_all_picker() {
  [ "\$#" -eq 2 ] && [ "\$1" = "resume" ] && [ "\$2" = "--all" ]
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

# Auto-continue a goal-mode Local turn that stopped before the goal was reached.
# Local models on the current backend sometimes end a turn before the task is
# finished, and Codex emits the same task_complete for a real finish and a
# premature stop. When CODEX_AGENT_GOAL_MODE is set, ask the tracker whether the
# final console message carries the goal-achieved END hook; if not, the stop is
# an interruption, so resume the session automatically with a continuation
# prompt — bounded by QWEN_CODEX_GOAL_MAX_CONTINUATIONS. Execs on continuation
# (never returns); returns otherwise so the normal follow-up prompt can run.
maybe_auto_continue_qwen_goal() {
  [ "\${CODEX_AGENT_GOAL_MODE:-}" = "1" ] || return 0
  { [ -n "\${CODEX_AGENT_QUEUE_ID:-}" ] || [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ]; } || return 0
  [ -x "\$tracker" ] || return 0
  { [ -t 0 ] && [ -t 2 ]; } || return 0
  local max continuation session_id selected_session_file decision_output decision cont_prompt
  max="\${QWEN_CODEX_GOAL_MAX_CONTINUATIONS:-8}"
  continuation=\$(( \${CODEX_AGENT_GOAL_CONTINUATION:-0} + 1 ))
  if [ "\$continuation" -gt "\$max" ]; then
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
  [ -n "\$session_id" ] || return 0
  decision_output="\$("\$tracker" goal-check --session-id "\$session_id" --codex-home "\$CODEX_HOME" 2>/dev/null || true)"
  decision="\$(printf '%s\n' "\$decision_output" | sed -n '1p')"
  [ "\$decision" = "continue" ] || return 0
  cont_prompt="\$(printf '%s\n' "\$decision_output" | sed -n '2,\$p')"
  if [ -z "\$cont_prompt" ]; then
    cont_prompt="Continue working toward the goal. You stopped before it was complete."
  fi
  restore_qwen_terminal_if_tty
  # Hold the loop before resuming so the user can break out. The wrapper ignores
  # SIGINT (trap ':' INT) so a premature stop never tears down the terminal; here
  # we temporarily catch it during a short countdown so pressing Ctrl-C cancels
  # the whole goal loop instead of silently advancing to the next continuation.
  local hold remaining aborted
  hold="\${QWEN_CODEX_GOAL_CONTINUE_DELAY:-5}"
  case "\$hold" in (*[!0-9]*|'') hold=5;; esac
  aborted=0
  printf '\n[goal mode] Local turn stopped before the goal was reached (%s/%s).\n' "\$continuation" "\$max" >&2
  trap 'aborted=1' INT
  remaining="\$hold"
  while [ "\$remaining" -gt 0 ]; do
    printf '\r[goal mode] continuing automatically in %ss — press Ctrl-C to stop. ' "\$remaining" >&2
    sleep 1
    [ "\$aborted" = "1" ] && break
    remaining=\$(( remaining - 1 ))
  done
  trap ':' INT
  printf '\r\033[K' >&2
  if [ "\$aborted" = "1" ]; then
    printf '[goal mode] Auto-continue cancelled — goal loop stopped.\n' >&2
    return 0
  fi
  printf '[goal mode] Continuing automatically (%s/%s).\n' "\$continuation" "\$max" >&2
  CODEX_AGENT_FOLLOWUP_CHAIN=1 CODEX_AGENT_QUEUE_ID= CODEX_AGENT_GOAL_CONTINUATION="\$continuation" exec "\$tracker" qr --session-id "\$session_id" "\$cont_prompt"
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
}

ensure_lmstudio_server

# Run the Local/Qwen Codex wrapper.
run_qwen_codex() {
  start_agent_tracking "\$@"
  local child_pid handoff_watcher_pid direct_watcher_pid queued_watcher_pid status selected_session_file marker_file direct_followup_session_id direct_followup_complete_count direct_followup_session_file
  handoff_watcher_pid=""
  direct_watcher_pid=""
  queued_watcher_pid=""
  selected_session_file=""
  marker_file=""
  direct_followup_session_id=""
  direct_followup_complete_count=0
  if is_qwen_resume_all_picker "\$@" && [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ] && [ -t 0 ] && [ -t 2 ]; then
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
        -m "\$CODEX_AGENT_LMSTUDIO_MODEL" \\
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
        -m "\$CODEX_AGENT_LMSTUDIO_MODEL" \\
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
        -m "\$CODEX_AGENT_LMSTUDIO_MODEL" \\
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
      -m "\$CODEX_AGENT_LMSTUDIO_MODEL" \\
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
  maybe_auto_continue_qwen_goal "\$@"
  prompt_for_qwen_followup "\$@"
fi
restore_qwen_terminal_if_tty
exit "\$status"
EOF
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$QWEN_CODEX_COMMAND"

  local qwen_i
  for qwen_i in {1..10}; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/qwen${qwen_i}"
  done
}

# refresh_qwen_notify_hook — Refresh an existing Local/Qwen notify hook without
#   reinstalling the isolated Codex runtime or deleting user state.
refresh_qwen_notify_hook() {
  if [ ! -d "$QWEN_CODEX_HOME" ]; then
    return 0
  fi

  local notify_agent_source="$ACC_DIR/scripts/notify_agent.py"
  run_as_target install -D -m 0755 "$notify_agent_source" "$QWEN_CODEX_HOME/notify_agent.py"
  write_qwen_config_toml "$QWEN_CODEX_HOME"
  # Regenerate the wrapper from the current template so shell-helper changes
  # (terminal handling, goal-mode auto-continue, follow-up) deploy without the
  # destructive full reinstall that would wipe the user's Local sessions.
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

# Install the Codex notification hook.
install_codex_notify_hook() {
  msg "Configuring Codex notify hook and agent wrappers"
  apt_install curl libportaudio2
  local notify_agent_source="$ACC_DIR/scripts/notify_agent.py"
  local codex_dir="$TARGET_HOME/.codex"
  local notify_script="$codex_dir/notify_agent.py"
  local tts_dir="$codex_dir/tts"
  local config_file="$codex_dir/config.toml"
  local bin_dir="$TARGET_HOME/.local/bin"
  install -d -m 0755 "$codex_dir" "$tts_dir" "$bin_dir"
  if [ "$(id -u)" -eq 0 ]; then
    chown -R "$TARGET_USER:$TARGET_USER" "$codex_dir" "$bin_dir"
  fi
  run_as_target bash -lc '
    set -euo pipefail
    cd "$1"
    if [ ! -s kokoro-v1.0.onnx ]; then
      curl -L --fail --continue-at - "$2" --output kokoro-v1.0.onnx
    fi
    if [ ! -s voices-v1.0.bin ]; then
      curl -L --fail --continue-at - "$3" --output voices-v1.0.bin
    fi
  ' _ "$codex_dir/tts" "$CODEX_TTS_MODEL_URL" "$CODEX_TTS_VOICES_URL"
  run_as_target install -D -m 0755 "$notify_agent_source" "$notify_script"
  local codex_status_line
  codex_status_line="$(toml_string_array CODEX_STATUS_LINE)"
  run_as_target env \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_STATUS_LINE_TOML="$codex_status_line" \
    python3 "$ACC_DIR/scripts/update_codex_config.py"
  cat >"$bin_dir/codex" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export CODEX_AGENT_LABEL="${CODEX_AGENT_LABEL:-Codex Agent}"
export CODEX__TTS_VOICE="${CODEX__TTS_VOICE:-__CODEX_TTS_VOICE__}"
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-}"
tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="codex-$$-$(date +%s)-${RANDOM:-0}"
export CODEX_AGENT_RUN_ID="$agent_run_id"

# Return whether this launch should include the test/development TTS marker.
acc_test_tts_overlay_needed() {
  local joined=" $* "
  joined="${joined,,}"
  case "$joined" in
    *pytest*|*" python -m unittest "*|*" python3 -m unittest "*|*" tests/"*|*" test "*|*" tests "*|*" tts"*|*" voice"*)
      return 0
      ;;
  esac
  return 1
}

# Start the test/development TTS marker without blocking the agent launch.
acc_start_test_tts_overlay_if_needed() {
  if [ -x "$tracker" ] && acc_test_tts_overlay_needed "$@"; then
    "$tracker" test-tts-overlay --codex-home "$CODEX_HOME" >/dev/null 2>&1 &
  fi
}

self="$(readlink -f "$0" 2>/dev/null || printf '%s\n' "$0")"
real_codex=""
for candidate in "$HOME/.local/node/bin/codex" /usr/local/bin/codex /usr/bin/codex "$HOME/.npm-global/bin/codex"; do
  if [ -x "$candidate" ]; then
    candidate_real="$(readlink -f "$candidate" 2>/dev/null || printf '%s\n' "$candidate")"
    if [ "$candidate_real" != "$self" ]; then
      real_codex="$candidate"
      break
    fi
  fi
done
if [ -z "$real_codex" ]; then
  echo "Unable to find the real codex binary outside $self" >&2
  exit 127
fi
if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" != "1" ] && [ -x "$tracker" ]; then
  terminal_device="$(tty 2>/dev/null || true)"
  "$tracker" start --quiet --token "$agent_run_id" --label "$CODEX_AGENT_LABEL" --kind codex --pid "$$" --cwd "$PWD" --command "codex $*" --voice "$CODEX__TTS_VOICE" --codex-home "$CODEX_HOME" --lmstudio-model "$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "${CODEX_AGENT_PROJECT_PATH:-}" --project-name "${CODEX_AGENT_PROJECT_NAME:-}" --instance-number "${CODEX_AGENT_INSTANCE:-}" --agent-display "${CODEX_AGENT_DISPLAY:-Codex Agent}" --queue-id "${CODEX_AGENT_QUEUE_ID:-}" --kitty-window-id "${KITTY_WINDOW_ID:-}" --terminal-device "$terminal_device" || true
  acc_start_test_tts_overlay_if_needed "$@"
fi

# Close the current agent tracker record.
finish_agent_tracking() {
  local status=$?
  trap - EXIT INT TERM
  if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" != "1" ] && [ -x "$tracker" ]; then
    "$tracker" finish --quiet --token "$agent_run_id" --status "$status" || true
  fi
  exit "$status"
}
trap finish_agent_tracking EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
"$real_codex" --yolo "$@"
EOF
  sed -i "s/__CODEX_TTS_VOICE__/${CODEX_TTS_VOICE//\//\\/}/g" "$bin_dir/codex"
  chmod 0755 "$bin_dir/codex"
  local codex_i
  for codex_i in {1..10}; do
    rm -f "$bin_dir/codex${codex_i}"
  done
  prewarm_codex_agent_tracker_start_voices "$codex_dir" "$CODEX_TTS_VOICE" "Codex Agent"
  if [ ! -f "$TARGET_HOME/.bashrc" ]; then
    touch "$TARGET_HOME/.bashrc"
  fi
  if ! grep -qs 'HOME/.local/bin' "$TARGET_HOME/.bashrc"; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$TARGET_HOME/.bashrc"
  fi
  if [ "$(id -u)" -eq 0 ]; then
    chown "$TARGET_USER":"$TARGET_USER" "$codex_dir" "$notify_script" "$config_file" "$bin_dir"
    chown "$TARGET_USER":"$TARGET_USER" "$TARGET_HOME/.bashrc"
    chown "$TARGET_USER":"$TARGET_USER" "$bin_dir/codex" 2>/dev/null || true
  fi
}
