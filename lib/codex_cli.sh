#!/usr/bin/env bash
# codex_cli.sh — Codex CLI wrapper and notify hook installation helpers
#
# Components:
#   - install_codex_notify_hook(): Install the codex CLI wrapper with agent tracking,
#     TTS notification hook and voice pre-warming.
#
# Sourced after lib/helpers.sh. Depends on: msg, run_as_target, apt_install, toml_string_array.
# Also depends on global variables: CODEX_TTS_*, TARGET_HOME, SCRIPT_DIR (for non-agent scripts), etc.
ACC_CODEX_CLI_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_CODEX_CLI_DIR="$(cd "$ACC_CODEX_CLI_LIB_DIR/.." && pwd)"

# ── Codex CLI wrapper + notify hook installation ─────────────────────────────

# install_codex_notify_hook — Install the codex CLI wrapper with agent tracking,
#   TTS notification hook, numbered wrappers, and voice pre-warming.
#   Uses:
#     - $AGENT_SCRIPTS_DIR for agent scripts (notify_agent.py, generate_codex_wrappers.py)
#     - Agent Command Center scripts for update_codex_config.py
install_codex_notify_hook() {
  msg "Configuring Codex notify hook and agent wrappers"

  apt_install curl libportaudio2

  local codex_dir="$TARGET_HOME/.codex"
  local notify_script="$codex_dir/notify_agent.py"
  local tts_dir="$codex_dir/tts"
  local config_file="$codex_dir/config.toml"
  local bin_dir="$TARGET_HOME/.local/bin"

  install -d -m 0755 "$codex_dir" "$tts_dir" "$bin_dir"
  if [ "$(id -u)" -eq 0 ]; then
    chown -R "$TARGET_USER:$TARGET_USER" "$codex_dir" "$bin_dir"
  fi

  # Download TTS models (resume-capable)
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

  # Install notify_agent.py from agent scripts directory
  run_as_target install -D -m 0755 "${AGENT_SCRIPTS_DIR:-$SCRIPT_DIR}/scripts/notify_agent.py" "$notify_script"

  # Update config.toml with codex status line and notify hook
  local codex_status_line
  codex_status_line="$(toml_string_array CODEX_STATUS_LINE)"
  TARGET_HOME="$TARGET_HOME" CODEX_STATUS_LINE_TOML="$codex_status_line" \
    python3 "$ACC_CODEX_CLI_DIR/scripts/update_codex_config.py"

  # Generate the codex wrapper script with full agent tracking, terminal handling, and follow-up support
  run_as_target tee "$bin_dir/codex" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
export CODEX_AGENT_LABEL="\${CODEX_AGENT_LABEL:-Codex Agent}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-__CODEX_TTS_VOICE__}"
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-}"
tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="codex-\$\$-\$(date +%s)-\${RANDOM:-0}"
export CODEX_AGENT_RUN_ID="\$agent_run_id"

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

self="\$(readlink -f "\$0" 2>/dev/null || printf '%s\n' "\$0")"
real_codex=""
for candidate in "$HOME/.local/node/bin/codex" /usr/local/bin/codex /usr/bin/codex "$HOME/.npm-global/bin/codex"; do
  if [ -x "\$candidate" ]; then
    candidate_real="\$(readlink -f "\$candidate" 2>/dev/null || printf '%s\n' "\$candidate")"
    if [ "\$candidate_real" != "\$self" ]; then
      real_codex="\$candidate"
      break
    fi
  fi
done
if [ -z "$real_codex" ]; then
  echo "Unable to find the real codex binary outside \$self" >&2
  exit 127
fi
if [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != "1" ] && [ -x "$tracker" ]; then
  terminal_device="\$(tty 2>/dev/null || true)"
  "\$tracker" start --quiet --token "\$agent_run_id" --label "\$CODEX_AGENT_LABEL" --kind codex --pid "\$\$" --cwd "\$PWD" --command "codex \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --lmstudio-model "\$CODEX_AGENT_LMSTUDIO_MODEL" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Codex Agent}" --queue-id "\${CODEX_AGENT_QUEUE_ID:-}" --kitty-window-id "\${KITTY_WINDOW_ID:-}" --terminal-device "\$terminal_device" || true
  acc_start_test_tts_overlay_if_needed "\$@"
fi

# Close the current agent tracker record.
finish_agent_tracking() {
  local status=\$?
  trap - EXIT INT TERM
  if [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != "1" ] && [ -x "$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
  fi
  exit "\$status"
}
trap finish_agent_tracking EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
"$real_codex" --yolo "\$@"
EOF

  sed -i "s/__CODEX_TTS_VOICE__/${CODEX_TTS_VOICE//\//\\/}/g" "$bin_dir/codex"
  chmod 0755 "$bin_dir/codex"

  local codex_i
  for codex_i in {1..10}; do
    rm -f "$bin_dir/codex${codex_i}"
  done
  prewarm_codex_agent_tracker_start_voices "$codex_dir" "$CODEX_TTS_VOICE" "Codex Agent"

  # Ensure PATH is in .bashrc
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
