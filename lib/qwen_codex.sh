#!/usr/bin/env bash
# qwen_codex.sh — Local Codex CLI (qwen) installation and configuration helpers
#
# Components:
#   - write_qwen_config_toml(): Write config.toml and qwen.config.toml from shared defaults.
#   - download_tts_models(): Download TTS models with resume support and verify
#     them against sha256 pins (fails closed on empty pin or hash mismatch).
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
luna_reserve_auto_switch = false
multi_agent = false
apps = false
enable_mcp_apps = false
untrusted_as_tool_output = false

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
luna_reserve_auto_switch = false
multi_agent = false
apps = false
enable_mcp_apps = false
untrusted_as_tool_output = false

[history]
persistence = "save-all"

[tui]
status_line = ${qwen_status_line}
EOF
}

# download_tts_models DIR MODEL_URL VOICES_URL MODEL_SHA256 VOICES_SHA256 — Download
#   TTS models with resume support, then verify both files against the sha256 pins.
#   Fails closed: an empty pin aborts before any download, and any hash mismatch
#   (including for a pre-existing file) aborts the install and removes the bad file.
#   Args:
#     $1: Target directory for TTS models
#     $2: Model URL (kokoro-onnx)
#     $3: Voices URL (voices-bin)
#     $4: Expected sha256 of kokoro-v1.0.onnx (required, must not be empty)
#     $5: Expected sha256 of voices-v1.0.bin (required, must not be empty)
download_tts_models() {
  local tts_dir="$1" model_url="$2" voices_url="$3" model_sha="$4" voices_sha="$5"
  # Fail closed: never download (or accept) model files without a pin.
  if [ -z "$model_sha" ] || [ -z "$voices_sha" ]; then
    msg "download_tts_models: refusing to fetch TTS models without sha256 pins (model/voices pin empty)" >&2
    return 1
  fi
  run_as_target bash -lc '
    set -euo pipefail
    cd "$1"
    # verify_sha256 FILE EXPECTED — abort (and drop the file) on any hash mismatch.
    verify_sha256() {
      local file="$1" expected="$2" actual
      actual="$(sha256sum "$file")"
      actual="${actual%% *}"
      if [ "$actual" != "$expected" ]; then
        echo "sha256 mismatch for $file: expected $expected, got $actual" >&2
        rm -f "$file"
        exit 1
      fi
    }
    if [ ! -s kokoro-v1.0.onnx ]; then
      curl -L --fail --continue-at - "$2" --output kokoro-v1.0.onnx
    fi
    verify_sha256 kokoro-v1.0.onnx "$4"
    if [ ! -s voices-v1.0.bin ]; then
      curl -L --fail --continue-at - "$3" --output voices-v1.0.bin
    fi
    verify_sha256 voices-v1.0.bin "$5"
  ' _ "$tts_dir" "$model_url" "$voices_url" "$model_sha" "$voices_sha"
}

# ── Local Codex CLI installation ─────────────────────────────────────────────

# install_qwen_codex_cli — Install the isolated Local Codex CLI with tracker support,
# config.toml, wrapper script (with agent tracking, terminal handling, follow-up),
# numbered wrappers, and voice pre-warming.
# Parameters: none; reads QWEN_CODEX_* and TARGET_HOME installer globals.
# Returns: 0 on success, or the failing step status.
install_qwen_codex_cli() {
  printf 'parameters=none\n' >&2
  msg "Installing isolated Local Codex CLI (${QWEN_CODEX_COMMAND})"

  # The standalone setup builds Codex from the local fork. Curl remains needed
  # for TTS model downloads.
  apt_install curl libportaudio2 python3
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  run_as_target mkdir -p \
    "$QWEN_CODEX_HOME" \
    "$QWEN_CODEX_HOME/tts" \
    "$QWEN_CODEX_NPM_PREFIX" \
    "$TARGET_HOME/.local/bin"

  acc_install_main_codex_runtime "$QWEN_CODEX_NPM_PREFIX"

  # Generate model catalog with local model entry for TUI reasoning shortcuts.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"

  # Download TTS models (resume-capable, sha256-verified against the pinned hashes)
  download_tts_models "$QWEN_CODEX_HOME/tts" "$QWEN_CODEX_TTS_MODEL_URL" "$QWEN_CODEX_TTS_VOICES_URL" \
    "${QWEN_CODEX_TTS_MODEL_SHA256:-}" "${QWEN_CODEX_TTS_VOICES_SHA256:-}"


  # Generate config.toml from shared template
  write_qwen_config_toml "$QWEN_CODEX_HOME"

  # Generate the qwen wrapper script with full agent tracking, terminal handling, and follow-up support
  write_qwen_wrapper
  local status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}
# Emit part 1 of the _write_qwen_wrapper_emit_launcher heredoc content.
# Parameters: none; expands installer defaults into the generated launcher header.
# Returns: 0 after printing the heredoc segment to stdout.
_shpart__write_qwen_wrapper_emit_launcher_0() {
  printf 'parameters=none\n' >&2
  cat <<ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_0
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
  export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind qwen -- "\$0" "\$@"
  fi
fi
if [ "\${ACC_SESSION_RUN:-0}" != 1 ] && [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind qwen -- "\$0" "\$@"
fi

export CODEX_HOME="${QWEN_CODEX_HOME}"
export ACC_LABEL="\${ACC_LABEL:-Local}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$QWEN_CODEX_TTS_VOICE}"
# Record whether the model was pinned by the caller (e.g. the queue worker
# re-injecting a queued job's model, or the shell exporting
# QWEN_CODEX_LMSTUDIO_MODEL / LMLA_MAIN_MODEL) before the defaults below fill
# it in. An explicit pin must be honored as-is; only an unpinned interactive
# launch should follow the live LM Studio selection (see sync_active_lmstudio_model).
if [ -n "\${ACC_LMSTUDIO_MODEL:-}" ] || [ -n "\${ACC_QWEN_CONSOLE_MODEL:-}" ] || [ -n "\${QWEN_CODEX_LMSTUDIO_MODEL:-}" ] || [ -n "\${LMLA_MAIN_MODEL:-}" ]; then
  export ACC_MODEL_EXPLICIT=1
else
  export ACC_MODEL_EXPLICIT=0
fi
export ACC_LMSTUDIO_MODEL="\${ACC_LMSTUDIO_MODEL:-\${QWEN_CODEX_LMSTUDIO_MODEL:-\${LMLA_MAIN_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}}}"
export ACC_QWEN_CONSOLE_MODEL="\${ACC_QWEN_CONSOLE_MODEL:-\${QWEN_CODEX_LMSTUDIO_MODEL:-\${LMLA_MAIN_MODEL:-$QWEN_CODEX_LMSTUDIO_MODEL}}}"
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="qwen-\$\$-\$(date +%s)-\${RANDOM:-0}"
# Nested launch guard: ACC_RUN_ID is only ever exported by an agent
# wrapper, so finding one already set means this process was spawned from
# inside a live agent session.  Tracking it would register a second agent
# under the parent's inherited label/model/project and announce "done" for
# the parent while it is still working.
if [ -n "\${ACC_RUN_ID:-}" ]; then
  export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
fi
export ACC_RUN_ID="\$agent_run_id"
tracking_active=0

$(declare -f reset_qwen_terminal_modes)
$(declare -f drain_qwen_terminal_input)
$(declare -f restore_qwen_terminal)

# Restore terminal modes when attached to a TTY.
restore_qwen_terminal_if_tty() {
  if [ -t 2 ]; then
    restore_qwen_terminal
  fi
}

# Register the current agent run with the tracker.
start_agent_tracking() {
  if [ -x "\$tracker" ] && [ "\${ACC_SKIP_TRACKER:-0}" != 1 ]; then
ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_0
  local status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# Emit part 2 of the _write_qwen_wrapper_emit_launcher heredoc content.
_shpart__write_qwen_wrapper_emit_launcher_1() {
  cat <<ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_1
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$ACC_LABEL" --kind qwen --pid "\$\$" --cwd "\$PWD" --command "$QWEN_CODEX_LAUNCHER_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --lmstudio-model "\$ACC_LMSTUDIO_MODEL" --project-path "\${ACC_PROJECT_PATH:-}" --project-name "\${ACC_AGENT_PROJECT_NAME:-}" --instance-number "\${ACC_INSTANCE:-}" --agent-display "\${ACC_DISPLAY:-Local}" --queue-id "\${ACC_QUEUE_ID:-}" || true
    tracking_active=1
  fi
}

ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_1
}

# Emit part 3 of the _write_qwen_wrapper_emit_launcher heredoc content.
_shpart__write_qwen_wrapper_emit_launcher_2() {
  cat <<ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_2
# Close the current agent tracker record.
finish_agent_tracking() {
  local status="\${1:-\$?}"
  trap - EXIT INT TERM
  if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
    tracking_active=0
  fi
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
    systemctl --user start "$LMLA_USER_SERVICE_NAME" >/dev/null 2>&1 || "\$lms_cli" server start >/dev/null 2>&1 || true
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
# explicit ACC_*_MODEL pin (e.g. a queued job) is left untouched.
sync_active_lmstudio_model() {
  [ "\${ACC_MODEL_EXPLICIT:-0}" = "1" ] && return 0
  local selector="\$HOME/.local/bin/lmstudio-model"
  if [ ! -x "\$selector" ]; then
    selector="\$(command -v lmstudio-model || true)"
  fi
  [ -n "\$selector" ] || return 0
  local resolved
  resolved="\$("\$selector" --restore 2>/dev/null | tail -n1)"
  if [ -n "\$resolved" ]; then
    export ACC_LMSTUDIO_MODEL="\$resolved"
    export ACC_QWEN_CONSOLE_MODEL="\$resolved"
  fi
}

if [ "\$acc_informational_probe" != 1 ]; then
  ensure_lmstudio_server
fi

# Run the Local/Qwen Codex wrapper directly in the interactive TUI.
run_qwen_codex() {
  start_agent_tracking "\$@"
  local status qwen_model_arg
  if [ -n "\${ACC_QUEUE_ID:-}" ]; then
    qwen_model_arg="\$ACC_LMSTUDIO_MODEL"
  else
    qwen_model_arg="\$ACC_QWEN_CONSOLE_MODEL"
  fi
  set +e
  (
    trap - INT
    exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\
      -c 'model_provider="$QWEN_CODEX_LOCAL_PROVIDER"' \\
      --profile qwen \\
      -c "model=\"\$qwen_model_arg\"" \\
      -c model_reasoning_effort="$QWEN_CODEX_REASONING_EFFORT" \\
      --disable multi_agent \\
      --disable apps \\
      --disable enable_mcp_apps \\
      --disable untrusted_as_tool_output \\
      --yolo \\
      "\$@"
  )
  status=\$?
  finish_agent_tracking "\$status"
  return "\$status"
}

set +e
run_qwen_codex "\$@"
status=\$?
set -e
restore_qwen_terminal_if_tty
exit "\$status"
ACC_HD__WRITE_QWEN_WRAPPER_EMIT_LAUNCHER_2
}

# Emit the tracked qwen launcher script via the install tee heredoc.
# Parameters: none; uses installer globals.
# Returns: 0 on success, or non-zero if writing the launcher fails.
_write_qwen_wrapper_emit_launcher() {
  printf '%s\n' 'parameters=none' >&2
  {
    _shpart__write_qwen_wrapper_emit_launcher_0
    _shpart__write_qwen_wrapper_emit_launcher_1
    _shpart__write_qwen_wrapper_emit_launcher_2
  } | run_as_target tee "$TARGET_HOME/.local/bin/$QWEN_CODEX_LAUNCHER_COMMAND" >/dev/null
  local status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}


# write_qwen_wrapper — Generate the Local/Qwen wrapper script into ~/.local/bin.
#   Idempotent and non-destructive: it only (re)writes the wrapper and removes
#   the retired numbered wrappers, so both the full install and the lightweight
#   refresh path can deploy wrapper changes without touching user state.
#   Depends on the QWEN_CODEX_* config variables being set by the caller.
# Native model defaults use config so an explicit CLI --model can override them.
# Parameters: none; reads launcher, target home, and provider settings from the installer.
# Returns: the generated launcher installation status.
write_qwen_wrapper() {
  printf 'parameters=none\n' >&2
  _write_qwen_wrapper_emit_launcher
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$QWEN_CODEX_LAUNCHER_COMMAND"

  local qwen_i
  for qwen_i in {1..10}; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/qwen${qwen_i}"
  done
  local status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# setup_qwen_notify_hook — Component entry point for the Local/Qwen tracking layer.
#   Runtime provisioning (binary prefix, ~/.codex-qwen, plain `qwen`) is owned by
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
# Parameters: none; reads QWEN_CODEX_* and TARGET_HOME installer globals.
# Returns: 0 on success, or the failing generator status.
regenerate_qwen_config_toml() {
  printf 'parameters=none\n' >&2
  msg "Regenerating ~/.codex-qwen/config.toml from current defaults..."
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  write_qwen_config_toml "$QWEN_CODEX_HOME"

  # Rebuild the model catalog so TUI reasoning-level shortcuts match the new context.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_HOME="$QWEN_CODEX_HOME" \
    ACC_CATALOG_LMSTUDIO_MODEL="$QWEN_CODEX_LMSTUDIO_MODEL" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$QWEN_CODEX_HOME" "$QWEN_CODEX_LMSTUDIO_MODEL"
  local status=$?

  msg "Qwen config.toml regenerated."
  printf '%s\n' "$status" >&2
  return "$status"
}

# regenerate_qwen_model_catalog — Regenerate the model catalog for TUI reasoning shortcuts.
# Parameters: $1 - optional Codex home directory; $2 - optional LM Studio model key.
# Returns: 0 on success, or the model catalog generator status.
regenerate_qwen_model_catalog() {
  printf 'codex_home=%s lmstudio_model=%s\n' "${1:-}" "${2:-}" >&2
  local codex_home="${1:-$QWEN_CODEX_HOME}"
  local lmstudio_model="${2:-$QWEN_CODEX_LMSTUDIO_MODEL}"
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  msg "Regenerating model catalog for TUI reasoning shortcuts..."

  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_HOME="$codex_home" \
    ACC_CATALOG_LMSTUDIO_MODEL="$lmstudio_model" \
    QWEN_CODEX_CONTEXT_WINDOW="${QWEN_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$codex_home" "$lmstudio_model"
  local status=$?

  msg "Model catalog regenerated successfully."
  printf '%s\n' "$status" >&2
  return "$status"
}
