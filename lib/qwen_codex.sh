#!/usr/bin/env bash
# qwen_codex.sh — Local Codex CLI (qwen) installation and configuration helpers
#
# Components:
#   - write_qwen_config_toml(): Write config.toml and qwen.config.toml from shared defaults.
#   - download_tts_models(): Download TTS models with resume support.
#   - install_qwen_codex_cli(): Install the isolated Local Codex CLI with TTS,
#     config.toml, wrapper script, numbered wrappers, and voice pre-warming.
#   - install_api_codex_cli(): Generate FreeLLMAPI wrapper scripts and coding
#     fallback-rank documentation.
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

# ── Shared helpers ───────────────────────────────────────────────────────────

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
model_supports_reasoning_summaries = false
model_reasoning_summary = "detailed"
model_reasoning_effort = "${QWEN_CODEX_REASONING_EFFORT}"
notify = ["python3", "${dest_dir}/notify_agent.py"]
model_catalog_json = "${dest_dir}/model-catalog.json"

[features]
multi_agent = false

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
model_supports_reasoning_summaries = false
model_reasoning_summary = "detailed"
model_reasoning_effort = "${QWEN_CODEX_REASONING_EFFORT}"
notify = ["python3", "${dest_dir}/notify_agent.py"]
model_catalog_json = "${dest_dir}/model-catalog.json"

[features]
multi_agent = false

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

  apt_install curl nodejs npm libportaudio2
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
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-163840}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"

  # Download TTS models (resume-capable)
  download_tts_models "$QWEN_CODEX_HOME/tts" "$QWEN_CODEX_TTS_MODEL_URL" "$QWEN_CODEX_TTS_VOICES_URL"

  run_as_target install -D -m 0755 "$notify_agent_source" "$QWEN_CODEX_HOME/notify_agent.py"

  # Generate config.toml from shared template
  write_qwen_config_toml "$QWEN_CODEX_HOME"

  # Generate the qwen wrapper script with full agent tracking, terminal handling, and follow-up support
  run_as_target tee "$TARGET_HOME/.local/bin/$QWEN_CODEX_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

export CODEX_HOME="${CODEX_HOME:-$QWEN_CODEX_HOME}"
export CODEX_AGENT_LABEL="\${CODEX_AGENT_LABEL:-Local}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$QWEN_CODEX_TTS_VOICE}"
export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}"
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="qwen-\$\$-\$(date +%s)-\${RANDOM:-0}"
tracking_active=0

start_agent_tracking() {
  if [ -x "\$tracker" ]; then
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$CODEX_AGENT_LABEL" --kind qwen --pid "\$\$" --cwd "\$PWD" --command "$QWEN_CODEX_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --lmstudio-model "\$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --workspace "\${CODEX_AGENT_WORKSPACE:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Local}" --queue-id "\${CODEX_AGENT_QUEUE_ID:-}" || true
    tracking_active=1
  fi
}

finish_agent_tracking() {
  local status="\${1:-\$?}"
  trap - EXIT INT TERM
  if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
    tracking_active=0
  fi
}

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

trap 'status=\$?; finish_agent_tracking "\$status"; exit "\$status"' EXIT
trap ':' INT
trap 'exit 143' TERM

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

run_qwen_codex() {
  start_agent_tracking
  set +e
  (
    trap - INT
    exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
      --oss \\
      --local-provider "$QWEN_CODEX_LOCAL_PROVIDER" \\
      --profile qwen \\
      -m "$QWEN_CODEX_LMSTUDIO_MODEL" \\
      -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
      --disable multi_agent \\
      --yolo \\
      "\$@"
  )
  local status=\$?
  finish_agent_tracking "\$status"
  return "\$status"
}

set +e
run_qwen_codex "\$@"
status=\$?
set -e
exit "\$status"
EOF
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$QWEN_CODEX_COMMAND"

  run_as_target env \
    PYTHONPATH="$ACC_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_HOME="$QWEN_CODEX_HOME" \
    QWEN_CODEX_NPM_PREFIX="$QWEN_CODEX_NPM_PREFIX" \
    QWEN_CODEX_LMSTUDIO_MODEL="$QWEN_CODEX_LMSTUDIO_MODEL" \
    QWEN_CODEX_LOCAL_PROVIDER="$QWEN_CODEX_LOCAL_PROVIDER" \
    QWEN_CODEX_TTS_VOICE="$QWEN_CODEX_TTS_VOICE" \
    QWEN_CODEX_REASONING_EFFORT="$QWEN_CODEX_REASONING_EFFORT" \
    QWEN_CODEX_WRAPPER_COUNT="$QWEN_CODEX_WRAPPER_COUNT" \
    python3 "$ACC_DIR/scripts/generate_qwen_wrappers.py"
}

# install_api_codex_cli — Generate FreeLLMAPI Codex wrappers.
#   Uses FreeLLMAPI's OpenAI-compatible endpoint with model=auto so the
#   FreeLLMAPI fallback chain handles budget exhaustion and failover.
install_api_codex_cli() {
  msg "Installing FreeLLMAPI Codex wrappers"
  local generate_api_wrappers_script="$ACC_DIR/scripts/generate_api_wrappers.py"
  run_as_target env \
    PYTHONPATH="$ACC_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    FREELLMAPI_BASE_URL="${FREELLMAPI_BASE_URL:-http://localhost:3001/v1}" \
    FREELLMAPI_MODEL="${FREELLMAPI_MODEL:-auto}" \
    FREELLMAPI_TTS_VOICE="${FREELLMAPI_TTS_VOICE:-${QWEN_CODEX_TTS_VOICE:-af_heart}}" \
    FREELLMAPI_WRAPPER_COUNT="${FREELLMAPI_WRAPPER_COUNT:-${QWEN_CODEX_WRAPPER_COUNT:-10}}" \
    python3 "$generate_api_wrappers_script"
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
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-163840}" \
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
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-163840}" \
    python3 "$model_catalog_script" "$codex_home" "$lmstudio_model"

  msg "Model catalog regenerated successfully."
}

install_codex_notify_hook() {
  msg "Configuring Codex notify hook and agent wrappers"
  apt_install curl libportaudio2
  local notify_agent_source="$ACC_DIR/scripts/notify_agent.py"
  local generate_wrappers_script="$ACC_DIR/scripts/generate_codex_wrappers.py"
  local codex_dir="$TARGET_HOME/.codex"
  local notify_script="$codex_dir/notify_agent.py"
  local tts_dir="$codex_dir/tts"
  local config_file="$codex_dir/config.toml"
  local bin_dir="$TARGET_HOME/.local/bin"
  local wrapper_count="${QWEN_CODEX_WRAPPER_COUNT}"
  install -d -m 0755 "$codex_dir" "$tts_dir" "$bin_dir"
  chown -R "$TARGET_USER:$TARGET_USER" "$codex_dir" "$bin_dir"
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
    python3 "${INSTALLATION_SCRIPTS_DIR:-${SCRIPT_DIR:-$ACC_DIR}}/scripts/update_codex_config.py"
  cat >"$bin_dir/codex" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export CODEX_AGENT_LABEL="${CODEX_AGENT_LABEL:-Codex Agent}"
export CODEX__TTS_VOICE="${CODEX__TTS_VOICE:-__CODEX_TTS_VOICE__}"
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-}"
tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="codex-$$-$(date +%s)-${RANDOM:-0}"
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
  "$tracker" start --quiet --token "$agent_run_id" --label "$CODEX_AGENT_LABEL" --kind codex --pid "$$" --cwd "$PWD" --command "codex $*" --voice "$CODEX__TTS_VOICE" --codex-home "$CODEX_HOME" --lmstudio-model "$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "${CODEX_AGENT_PROJECT_PATH:-}" --project-name "${CODEX_AGENT_PROJECT_NAME:-}" --workspace "${CODEX_AGENT_WORKSPACE:-}" --instance-number "${CODEX_AGENT_INSTANCE:-}" --agent-display "${CODEX_AGENT_DISPLAY:-Codex Agent}" --queue-id "${CODEX_AGENT_QUEUE_ID:-}" || true
fi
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
  TARGET_HOME="$TARGET_HOME" CODEX_WRAPPER_COUNT="$wrapper_count" CODEX_TTS_VOICE="$CODEX_TTS_VOICE" \
    python3 "$generate_wrappers_script"
  local codex_start_labels=("Codex")
  local codex_wrapper_count="$wrapper_count"
  if [[ ! "$codex_wrapper_count" =~ ^[0-9]+$ ]] || [ "$codex_wrapper_count" -lt 1 ]; then
    codex_wrapper_count=1
  fi
  local codex_i
  for ((codex_i = 1; codex_i <= codex_wrapper_count; codex_i++)); do
    codex_start_labels+=("Codex $codex_i")
  done
  prewarm_codex_agent_tracker_start_voices "$codex_dir" "$CODEX_TTS_VOICE" "${codex_start_labels[@]}"
  if [ ! -f "$TARGET_HOME/.bashrc" ]; then
    touch "$TARGET_HOME/.bashrc"
  fi
  if ! grep -qs 'HOME/.local/bin' "$TARGET_HOME/.bashrc"; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$TARGET_HOME/.bashrc"
  fi
  chown "$TARGET_USER":"$TARGET_USER" "$codex_dir" "$notify_script" "$config_file" "$bin_dir"
  chown "$TARGET_USER":"$TARGET_USER" "$TARGET_HOME/.bashrc"
  chown "$TARGET_USER":"$TARGET_USER" "$bin_dir"/codex* 2>/dev/null || true
}
