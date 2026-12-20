#!/usr/bin/env bash
# openrouter_codex.sh — OpenRouter Codex CLI (oa/openr) installation helpers.
#
# A second isolated Codex instance, modeled on the Local/Qwen one in
# qwen_codex.sh, that talks to the OpenRouter HTTP API instead of a local LM
# Studio server. It ships two launchers:
#   - the tracked launcher (OPENROUTER_CODEX_LAUNCHER_COMMAND, default
#               `openrouter`) — the full tracking-aware agent (tracker, TTS voice,
#               and follow-up), analogous to the
#               `qwen` launcher. The user-facing `oa` command is the shared
#               dispatcher front-end (codex_agent_tracker.sh) that execs it, so
#               `oa` gets prompt joining, default `/goal`, and `-l/-m/-h` exactly
#               like `ca`.
#   - `openr` — a plain, un-tracked launcher into the same OpenRouter Codex home,
#               analogous to the plain `codex` wrapper.
#
# The model is configurable (OPENROUTER_CODEX_MODEL, default
# stealth/ox-alpha);
# the OpenRouter API key is read at runtime from the OPENROUTER_API_KEY env var
# or the project repo `.env` (the same OpenRouter key file the Kitty title
# integration consumes).
#
# Components:
#   - write_openrouter_config_toml(): Write config.toml from shared defaults.
#   - install_openrouter_codex_cli(): Provision the isolated OpenRouter runtime.
#   - write_openrouter_wrapper() / write_openrouter_plain_wrapper(): launchers.
#   - setup_openrouter_notify_hook(): component entry point (install or refresh).
#   - refresh_openrouter_notify_hook(): non-destructive refresh.
#   - detect_openrouter_notify_hook() / uninstall_openrouter_notify_hook().
#
# Sourced after installer helpers. Depends on: msg, log, run_as_target,
# apt_install, and toml_string_array.
# Also depends on globals: OPENROUTER_CODEX_*, TARGET_HOME, ACC dirs.
ACC_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_DIR="$(cd "$ACC_LIB_DIR/.." && pwd)"
source "$ACC_LIB_DIR/qwen_terminal.sh"
source "$ACC_LIB_DIR/repo_paths.sh"

# _openrouter_env_file — resolve the primary project checkout's `.env` that
# holds the OpenRouter API key, so generated launchers remain valid after the
# installer worktree is removed. OPENROUTER_CODEX_ENV_FILE remains the explicit
# runtime override in each generated launcher.
_openrouter_env_file() {
  acc_project_env_file "${AGENT_COMMAND_CENTER_DIR:-$ACC_DIR}"
}

# ensure_openrouter_cwd_trusted — Mark the current working directory as trusted in the
# OpenRouter Codex config so Codex skips the interactive "Do you trust the
# contents of this directory?" gate and auto-pursues the prompt (matching how the
# main ca/Codex instance behaves). Codex 0.143.0 matches trust by the EXACT cwd
# — parent [projects] entries do not cascade to subdirectories — so the launcher
# ensures the launch directory is present on every run. Idempotent: it only ever
# appends to the [projects] trust table and never touches the rest of the config.
ensure_openrouter_cwd_trusted() {
  local cfg="${CODEX_HOME:-$OPENROUTER_CODEX_HOME}/config.toml" key
  [ -f "$cfg" ] || return 0
  key="$PWD"
  # Already trusted? Fast exit (avoid rewriting the config on every launch).
  grep -qxF "[projects.\"$key\"]" "$cfg" && return 0
  if ! grep -qF 'trust_level' "$cfg"; then
    printf '\n[projects."%s"]\ntrust_level = "trusted"\n' "$key" >>"$cfg"
    return 0
  fi
  printf '\n[projects."%s"]\ntrust_level = "trusted"\n' "$key" >>"$cfg"
}

# write_openrouter_config_toml DEST_DIR — Write config.toml from current defaults.
write_openrouter_config_toml() {
  local dest_dir="$1"
  local status_line
  if declare -F _acc_status_bar_selection_toml >/dev/null 2>&1 \
    && status_line="$(_acc_status_bar_selection_toml openrouter)"; then
    :
  else
    status_line="$(toml_string_array OPENROUTER_CODEX_STATUS_LINE)"
  fi
  run_as_target tee "${dest_dir}/config.toml" >/dev/null <<EOF
model = "${OPENROUTER_CODEX_MODEL}"
model_provider = "${OPENROUTER_CODEX_PROVIDER}"
model_context_window = ${OPENROUTER_CODEX_CONTEXT_WINDOW}
model_auto_compact_token_limit = ${OPENROUTER_CODEX_AUTO_COMPACT_TOKEN_LIMIT}
approval_policy = "never"
sandbox_mode = "danger-full-access"
model_reasoning_effort = "${OPENROUTER_CODEX_REASONING_EFFORT}"
model_catalog_json = "${dest_dir}/model-catalog.json"

[model_providers.${OPENROUTER_CODEX_PROVIDER}]
name = "${OPENROUTER_CODEX_PROVIDER_NAME}"
base_url = "${OPENROUTER_CODEX_BASE_URL}"
env_key = "${OPENROUTER_CODEX_ENV_KEY}"
request_max_retries = ${OPENROUTER_CODEX_REQUEST_MAX_RETRIES}
stream_max_retries = ${OPENROUTER_CODEX_STREAM_MAX_RETRIES}
stream_idle_timeout_ms = ${OPENROUTER_CODEX_STREAM_IDLE_TIMEOUT_MS}

[features]
luna_reserve_auto_switch = false
multi_agent = false
apps = false
enable_mcp_apps = false

[history]
persistence = "save-all"

[tui]
status_line = ${status_line}
EOF
}

# ── OpenRouter Codex CLI installation ────────────────────────────────────────

# install_openrouter_codex_cli — Install the isolated OpenRouter Codex CLI with
# tracker support, config.toml, and both launchers.
install_openrouter_codex_cli() {
  msg "Installing isolated OpenRouter Codex CLI (${OPENROUTER_CODEX_COMMAND}/${OPENROUTER_CODEX_PLAIN_COMMAND})"

  # Codex matches the local fork's main build; curl and Python support the
  # provider config and model catalog steps below.
  apt_install curl python3
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  run_as_target mkdir -p \
    "$OPENROUTER_CODEX_HOME" \
    "$OPENROUTER_CODEX_NPM_PREFIX" \
    "$TARGET_HOME/.local/bin"

  acc_install_main_codex_runtime "$OPENROUTER_CODEX_NPM_PREFIX"

  # Generate model catalog for TUI reasoning shortcuts.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${OPENROUTER_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$OPENROUTER_CODEX_HOME" "$OPENROUTER_CODEX_MODEL"

  write_openrouter_config_toml "$OPENROUTER_CODEX_HOME"
  write_openrouter_wrapper
  write_openrouter_plain_wrapper

  openrouter_api_key_notice
}

# openrouter_api_key_notice — remind the user to populate the OpenRouter API key
# in the project repo `.env` before the OpenRouter Codex agent can talk to the
# API. Surfaced through the shared installer `msg` channel so it appears in the
# install log and the end-of-run notes.
openrouter_api_key_notice() {
  local env_file
  env_file="$(_openrouter_env_file)"
  msg "NOTE: The OpenRouter Codex agent (${OPENROUTER_CODEX_COMMAND}/${OPENROUTER_CODEX_PLAIN_COMMAND}) needs an OpenRouter API key."
  msg "      Add a line 'OPENROUTER_API_KEY=sk-or-...' to: ${env_file}"
  msg "      (or export OPENROUTER_API_KEY in your shell). Until then, ${OPENROUTER_CODEX_COMMAND} will refuse to reach OpenRouter."
}
# Emit part 1 of the _write_openrouter_wrapper_emit_launcher heredoc content.
_shpart__write_openrouter_wrapper_emit_launcher_0() {
  cat <<ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_0
#!/usr/bin/env bash
set -euo pipefail

# Direct openrouter use joins ACC's persistent tmux-session path.  The
# marker is set by raw-launch so the wrapper recreated inside tmux runs native.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind openrouter -- "\$0" "\$@"
  fi
fi
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind openrouter -- "\$0" "\$@"
fi

export CODEX_HOME="${OPENROUTER_CODEX_HOME}"
$(declare -f ensure_openrouter_cwd_trusted)
export CODEX_AGENT_LABEL="\${CODEX_AGENT_LABEL:-OpenRouter}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$OPENROUTER_CODEX_TTS_VOICE}"
export CODEX_AGENT_MODEL_NAME="\${CODEX_AGENT_MODEL_NAME:-$OPENROUTER_CODEX_MODEL}"

# Load the OpenRouter API key from the project repo .env when not already set.
openrouter_env_file="\${OPENROUTER_CODEX_ENV_FILE:-$env_file}"
if [ -z "\${OPENROUTER_API_KEY:-}" ] && [ -f "\$openrouter_env_file" ]; then
  key_line="\$(grep -E '^[[:space:]]*OPENROUTER_API_KEY=' "\$openrouter_env_file" 2>/dev/null | tail -n1 || true)"
  if [ -n "\$key_line" ]; then
    key_val="\${key_line#*=}"
    key_val="\${key_val%\$'\r'}"
    key_val="\${key_val#[\"']}"
    key_val="\${key_val%[\"']}"
    export OPENROUTER_API_KEY="\$key_val"
  fi
fi
if [ -z "\${OPENROUTER_API_KEY:-}" ]; then
  printf 'oa: OPENROUTER_API_KEY is not set. Add it to %s or export it before running oa.\n' "\$openrouter_env_file" >&2
  exit 1
fi

tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="openrouter-\$\$-\$(date +%s)-\${RANDOM:-0}"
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

$(declare -f reset_qwen_terminal_modes)
$(declare -f ensure_openrouter_cwd_trusted)
$(declare -f drain_qwen_terminal_input)
$(declare -f restore_qwen_terminal)
$(declare -f sanitize_qwen_followup)
$(declare -f consume_qwen_escape_sequence)
$(declare -f append_qwen_followup_char)
$(declare -f read_qwen_followup)

# Restore terminal modes when attached to a TTY.
restore_terminal_if_tty() {
  if [ -t 2 ]; then
    restore_qwen_terminal
ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_0
}

# Emit part 2 of the _write_openrouter_wrapper_emit_launcher heredoc content.
_shpart__write_openrouter_wrapper_emit_launcher_1() {
  cat <<ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_1
  fi
}

ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_1
}

# Emit part 3 of the _write_openrouter_wrapper_emit_launcher heredoc content.
_shpart__write_openrouter_wrapper_emit_launcher_2() {
  cat <<ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_2
# Register the current OpenRouter agent run with the tracker.
start_agent_tracking() {
  if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]; then
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$CODEX_AGENT_LABEL" --kind openrouter --pid "\$\$" --cwd "\$PWD" --command "$OPENROUTER_CODEX_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --model-name "\$CODEX_AGENT_MODEL_NAME" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-OpenRouter}" --queue-id "\${CODEX_AGENT_QUEUE_ID:-}" --followup-chain "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" || true
    tracking_active=1
  fi
}

# Close the current OpenRouter agent tracker record.
finish_agent_tracking() {
  local status="\${1:-\$?}"
  trap - EXIT INT TERM
  if [ "\$tracking_active" = "1" ] && [ -x "\$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
    tracking_active=0
  fi
}

# Return whether interactive follow-up prompting is allowed for these args.
should_prompt_for_followup() {
  local arg
  for arg in "\$@"; do
    case "\$arg" in
      -h|--help|-V|--version) return 1 ;;
    esac
  done
  return 0
}

# Run the interactive OpenRouter follow-up loop after a completed run.
prompt_for_followup() {
  local session_id followup
  if ! should_prompt_for_followup "\$@"; then
    return 0
  fi
  if [ "\${OPENROUTER_CODEX_WAIT_FOR_FOLLOWUP:-1}" != "1" ] || { [ -z "\${CODEX_AGENT_QUEUE_ID:-}" ] && [ "\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" != "1" ]; } || [ ! -t 0 ] || [ ! -t 2 ] || [ ! -x "\$tracker" ]; then
    return 0
  fi
  session_id="\$("\$tracker" latest-session-id --kind openrouter --cwd "\$PWD" --codex-home "\$CODEX_HOME" 2>/dev/null || true)"
  if [ -z "\$session_id" ]; then
    return 0
  fi
  restore_terminal_if_tty
  printf '\nType a prompt to continue this OpenRouter session. Empty input exits.\n' >&2
  printf 'oa follow-up> ' >&2
  if followup="\$(read_qwen_followup)"; then
    restore_terminal_if_tty
    if [ -n "\$followup" ]; then
      CODEX_AGENT_FOLLOWUP_CHAIN=1 CODEX_AGENT_QUEUE_ID= exec "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_LAUNCHER_COMMAND" resume "\$session_id" "\$followup"
    fi
  else
    restore_terminal_if_tty
  fi
  return 0
}

trap 'status=\$?; finish_agent_tracking "\$status"; restore_terminal_if_tty; exit "\$status"' EXIT
trap ':' INT
trap 'status=143; finish_agent_tracking "\$status"; restore_terminal_if_tty; exit "\$status"' TERM

# Launch the OpenRouter Codex CLI under tracking and wait for it to exit.
# Runs codex in the foreground (a subshell that clears the INT trap and execs)
# so the interactive TUI keeps ownership of the terminal, mirroring the Local
# Codex wrapper's normal launch path.
run_openrouter_codex() {
  start_agent_tracking "\$@"
  ensure_openrouter_cwd_trusted
  local status
  set +e
  (
ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_2
}

# Emit part 4 of the _write_openrouter_wrapper_emit_launcher heredoc content.
_shpart__write_openrouter_wrapper_emit_launcher_3() {
  cat <<ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_3
    trap - INT
    exec "$OPENROUTER_CODEX_NPM_PREFIX/bin/codex" \\
      -c model_provider="$OPENROUTER_CODEX_PROVIDER" \\
      -c model_providers.$OPENROUTER_CODEX_PROVIDER.request_max_retries=$OPENROUTER_CODEX_REQUEST_MAX_RETRIES \\
      -c model_providers.$OPENROUTER_CODEX_PROVIDER.stream_max_retries=$OPENROUTER_CODEX_STREAM_MAX_RETRIES \\
      -c model_providers.$OPENROUTER_CODEX_PROVIDER.stream_idle_timeout_ms=$OPENROUTER_CODEX_STREAM_IDLE_TIMEOUT_MS \\
      -c 'model="$OPENROUTER_CODEX_MODEL"' \\
      --disable multi_agent \\
      --disable apps \\
      --disable enable_mcp_apps \\
      --yolo \\
      "\$@"
  )
  status=\$?
  finish_agent_tracking "\$status"
  return "\$status"
}

ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_3
}

# Emit part 5 of the _write_openrouter_wrapper_emit_launcher heredoc content.
_shpart__write_openrouter_wrapper_emit_launcher_4() {
  cat <<ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_4
set +e
run_openrouter_codex "\$@"
status=\$?
set -e
restore_terminal_if_tty
if [ "\$status" -eq 0 ]; then
  prompt_for_followup "\$@"
fi
restore_terminal_if_tty
exit "\$status"
ACC_HD__WRITE_OPENROUTER_WRAPPER_EMIT_LAUNCHER_4
}

# Emit the tracked openrouter launcher script via the install tee heredoc.
_write_openrouter_wrapper_emit_launcher() {
  {
    _shpart__write_openrouter_wrapper_emit_launcher_0
    _shpart__write_openrouter_wrapper_emit_launcher_1
    _shpart__write_openrouter_wrapper_emit_launcher_2
    _shpart__write_openrouter_wrapper_emit_launcher_3
    _shpart__write_openrouter_wrapper_emit_launcher_4
  } |   run_as_target tee "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_LAUNCHER_COMMAND" >/dev/null
}


# write_openrouter_wrapper — Generate the isolated tracked OpenRouter launcher.
#   Installed under OPENROUTER_CODEX_LAUNCHER_COMMAND (not `oa`): the user-facing
#   `oa` command is the shared dispatcher front-end (generated in
#   codex_agent_tracker.sh), which execs this launcher for the `openrouter` kind.
#   That mirrors the `qa` -> `qwen` split so prompt joining, default `/goal`, and
#   `-l/-m/-h` reasoning selection are handled once by the dispatcher rather than
#   duplicated here. Idempotent and non-destructive: only (re)writes the launcher.
# Native model defaults use config so an explicit CLI --model can override them.
write_openrouter_wrapper() {
  local env_file
  env_file="$(_openrouter_env_file)"
  if declare -F log >/dev/null 2>&1; then
    log "info" "Generating tracked OpenRouter launcher with credential file $env_file"
  fi
  _write_openrouter_wrapper_emit_launcher
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_LAUNCHER_COMMAND"
}

# write_openrouter_plain_wrapper — Generate the plain `openr` launcher into
#   the OpenRouter Codex home.  When ACC is installed it joins the shared tmux
#   session path, then preserves its raw, un-tracked runtime behavior.
write_openrouter_plain_wrapper() {
  local env_file
  env_file="$(_openrouter_env_file)"
  if declare -F log >/dev/null 2>&1; then
    log "info" "Generating plain OpenRouter launcher with credential file $env_file"
  fi
  run_as_target tee "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_PLAIN_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind openrouter -- "\$0" "\$@"
  fi
fi
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind openrouter -- "\$0" "\$@"
fi

export CODEX_HOME="${OPENROUTER_CODEX_HOME}"
$(declare -f ensure_openrouter_cwd_trusted)

openrouter_env_file="\${OPENROUTER_CODEX_ENV_FILE:-$env_file}"
if [ -z "\${OPENROUTER_API_KEY:-}" ] && [ -f "\$openrouter_env_file" ]; then
  key_line="\$(grep -E '^[[:space:]]*OPENROUTER_API_KEY=' "\$openrouter_env_file" 2>/dev/null | tail -n1 || true)"
  if [ -n "\$key_line" ]; then
    key_val="\${key_line#*=}"
    key_val="\${key_val%\$'\r'}"
    key_val="\${key_val#[\"']}"
    key_val="\${key_val%[\"']}"
    export OPENROUTER_API_KEY="\$key_val"
  fi
fi
if [ -z "\${OPENROUTER_API_KEY:-}" ]; then
  printf 'openr: OPENROUTER_API_KEY is not set. Add it to %s or export it before running openr.\n' "\$openrouter_env_file" >&2
  exit 1
fi

ensure_openrouter_cwd_trusted
exec "$OPENROUTER_CODEX_NPM_PREFIX/bin/codex" \\
  -c model_provider="$OPENROUTER_CODEX_PROVIDER" \\
  -c model_providers.$OPENROUTER_CODEX_PROVIDER.request_max_retries=$OPENROUTER_CODEX_REQUEST_MAX_RETRIES \\
  -c model_providers.$OPENROUTER_CODEX_PROVIDER.stream_max_retries=$OPENROUTER_CODEX_STREAM_MAX_RETRIES \\
  -c model_providers.$OPENROUTER_CODEX_PROVIDER.stream_idle_timeout_ms=$OPENROUTER_CODEX_STREAM_IDLE_TIMEOUT_MS \\
  -c 'model="$OPENROUTER_CODEX_MODEL"' \
  --yolo \
  "\$@"
EOF
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_PLAIN_COMMAND"
}

# setup_openrouter_notify_hook — Component entry point for the OpenRouter tracking layer.
#   Runtime provisioning (binary prefix, ~/.codex-openrouter, plain `openr`) is owned
#   by linux_codex_claude_code_setup. ACC only refreshes config and the tracked
#   launcher when the CLI-provisioned home already exists.
setup_openrouter_notify_hook() {
  if [ ! -d "$OPENROUTER_CODEX_HOME" ]; then
    msg "Skipping OpenRouter tracking refresh: $OPENROUTER_CODEX_HOME is absent (install openrouter_cli from linux_codex_claude_code_setup first)"
    return 0
  fi
  refresh_openrouter_notify_hook
}

# refresh_openrouter_notify_hook — Refresh config + launchers without wiping
#   the user's existing OpenRouter sessions.
refresh_openrouter_notify_hook() {
  if [ ! -d "$OPENROUTER_CODEX_HOME" ]; then
    return 0
  fi
  write_openrouter_config_toml "$OPENROUTER_CODEX_HOME"
  regenerate_openrouter_model_catalog "$OPENROUTER_CODEX_HOME" "$OPENROUTER_CODEX_MODEL"
  write_openrouter_wrapper
  openrouter_api_key_notice
}

# regenerate_openrouter_model_catalog — Rebuild the TUI reasoning-shortcut catalog.
regenerate_openrouter_model_catalog() {
  local codex_home="${1:-$OPENROUTER_CODEX_HOME}"
  local model="${2:-$OPENROUTER_CODEX_MODEL}"
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${OPENROUTER_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$codex_home" "$model"
}

# detect_openrouter_notify_hook — Report installed when the runtime home exists.
detect_openrouter_notify_hook() {
  [ -d "$OPENROUTER_CODEX_HOME" ] || [ -x "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_LAUNCHER_COMMAND" ]
}

# uninstall_openrouter_notify_hook — Remove the isolated runtime and launchers.
#   The `oa` front-end itself is owned by the shared dispatcher command loop
#   (codex_agent_tracker.sh); here we only remove the OpenRouter-owned launchers.
uninstall_openrouter_notify_hook() {
  run_as_target rm -f "$TARGET_HOME/.local/bin/$OPENROUTER_CODEX_LAUNCHER_COMMAND"
}
