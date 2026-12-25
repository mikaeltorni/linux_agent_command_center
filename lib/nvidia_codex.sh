#!/usr/bin/env bash
# nvidia_codex.sh — NVIDIA Codex CLI (na/nvi) installation helpers.
#
# A third isolated Codex instance, modeled on the OpenRouter one in
# openrouter_codex.sh, that talks to the NVIDIA build HTTP API
# (integrate.api.nvidia.com, OpenAI-compatible) instead of OpenRouter or a local
# LM Studio server. It ships two launchers:
#   - the tracked launcher (NVIDIA_CODEX_LAUNCHER_COMMAND, default
#               `nvidia`) — the full tracking-aware agent (tracker, TTS voice,
#               follow-up), analogous to the
#               `qwen` launcher. The user-facing `na` command is the shared
#               dispatcher front-end (codex_agent_tracker.sh) that execs it, so
#               `na` gets prompt joining, default `/goal`, and `-l/-m/-h` exactly
#               like `ca`.
#   - `nvi` — a plain, un-tracked launcher into the same NVIDIA Codex home,
#               analogous to the plain `codex` wrapper.
#
# The model is configurable (NVIDIA_CODEX_MODEL, default deepseek-ai/deepseek-v4-pro);
# the NVIDIA API key is read at runtime from the NVIDIA_API_KEY env var
# or the project repo `.env`.
#
# Components:
#   - write_nvidia_config_toml(): Write config.toml from shared defaults.
#   - install_nvidia_codex_cli(): Provision the isolated NVIDIA runtime.
#   - write_nvidia_wrapper() / write_nvidia_plain_wrapper(): launchers.
#   - install_nvidia_responses_proxy(): proxy binary + user service, loopback-
#     and upstream-allowlist guarded.
#   - nvidia_proxy_host_is_loopback(): refuse non-loopback NVIDIA_CODEX_PROXY_HOST.
#   - nvidia_proxy_upstream_allowed() / nvidia_proxy_upstream(): refuse a
#     non-allowlisted proxy upstream (NVIDIA_CODEX_BASE_URL); empty -> default.
#   - setup_nvidia_notify_hook(): component entry point (install or refresh).
#   - refresh_nvidia_notify_hook(): non-destructive refresh.
#   - detect_nvidia_notify_hook() / uninstall_nvidia_notify_hook().
#
# Sourced after installer helpers. Depends on: msg, log, run_as_target,
# apt_install, and toml_string_array.
# Also depends on globals: NVIDIA_CODEX_*, TARGET_HOME, ACC dirs.
ACC_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_DIR="$(cd "$ACC_LIB_DIR/.." && pwd)"
source "$ACC_LIB_DIR/qwen_terminal.sh"
source "$ACC_LIB_DIR/repo_paths.sh"
source "$ACC_LIB_DIR/acc_rust_tools.sh"

# _nvidia_env_file — resolve the primary project checkout's `.env` that holds
# the NVIDIA API key, so generated launchers remain valid after the installer
# worktree is removed. NVIDIA_CODEX_ENV_FILE remains the explicit runtime
# override in each generated launcher.
_nvidia_env_file() {
  acc_project_env_file "${ACC_DIR:-$ACC_DIR}"
}

# ensure_nvidia_cwd_trusted — Mark the current working directory as trusted in the
# NVIDIA Codex config so Codex skips the interactive "Do you trust the contents
# of this directory?" gate and auto-pursues the prompt (matching how the main
# ca/Codex instance behaves). Codex 0.143.0 matches trust by the EXACT cwd —
# parent [projects] entries do not cascade to subdirectories — so the launcher
# ensures the launch directory is present on every run. Idempotent: it only ever
# appends to the [projects] trust table and never touches the rest of the config.
ensure_nvidia_cwd_trusted() {
  local cfg="${CODEX_HOME:-$NVIDIA_CODEX_HOME}/config.toml" key
  [ -f "$cfg" ] || return 0
  key="$PWD"
  grep -qxF "[projects.\"$key\"]" "$cfg" && return 0
  if ! grep -qF 'trust_level' "$cfg"; then
    printf '\n[projects."%s"]\ntrust_level = "trusted"\n' "$key" >>"$cfg"
    return 0
  fi
  printf '\n[projects."%s"]\ntrust_level = "trusted"\n' "$key" >>"$cfg"
}

# write_nvidia_config_toml DEST_DIR — Write config.toml from current defaults.
write_nvidia_config_toml() {
  local dest_dir="$1"
  local status_line
  if declare -F _acc_status_bar_selection_toml >/dev/null 2>&1 \
    && status_line="$(_acc_status_bar_selection_toml nvidia)"; then
    :
  else
    status_line="$(toml_string_array NVIDIA_CODEX_STATUS_LINE)"
  fi
  run_as_target tee "${dest_dir}/config.toml" >/dev/null <<EOF
model = "${NVIDIA_CODEX_MODEL}"
model_provider = "${NVIDIA_CODEX_PROVIDER}"
model_context_window = ${NVIDIA_CODEX_CONTEXT_WINDOW}
model_auto_compact_token_limit = ${NVIDIA_CODEX_AUTO_COMPACT_TOKEN_LIMIT}
approval_policy = "never"
sandbox_mode = "danger-full-access"
# Show reasoning traces in the TUI (mirrors the qa/Qwen instance). Without these
# Codex reports "reasoning summaries: none" and hides the model's thinking; the
# proxy already forwards each model's reasoning_content as Responses reasoning
# summary events, so these make Codex render them.
model_supports_reasoning_summaries = true
model_reasoning_summary = "detailed"
model_reasoning_effort = "${NVIDIA_CODEX_REASONING_EFFORT}"
model_catalog_json = "${dest_dir}/model-catalog.json"

[model_providers.${NVIDIA_CODEX_PROVIDER}]
name = "${NVIDIA_CODEX_PROVIDER_NAME}"
# Point at the local Responses->Chat proxy, not the raw NVIDIA endpoint: Codex
# speaks only the Responses API and NVIDIA speaks only Chat Completions. The
# proxy (nvidia-responses-proxy user service) forwards to ${NVIDIA_CODEX_BASE_URL}.
base_url = "${NVIDIA_CODEX_PROVIDER_BASE_URL}"
env_key = "${NVIDIA_CODEX_ENV_KEY}"
wire_api = "${NVIDIA_CODEX_WIRE_API}"

[features]
luna_reserve_auto_switch = false
multi_agent = false
apps = false
enable_mcp_apps = false
untrusted_as_tool_output = false

[history]
persistence = "save-all"

[tui]
status_line = ${status_line}
EOF
}

# ── NVIDIA Codex CLI installation ────────────────────────────────────────

# install_nvidia_codex_cli — Install the isolated NVIDIA Codex CLI with
# tracker support, config.toml, and both launchers.
install_nvidia_codex_cli() {
  msg "Installing isolated NVIDIA Codex CLI (${NVIDIA_CODEX_COMMAND}/${NVIDIA_CODEX_PLAIN_COMMAND})"

  # Codex matches the local fork's main build; curl and Python support the
  # provider config and model catalog steps below.
  apt_install curl python3
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"

  run_as_target mkdir -p \
    "$NVIDIA_CODEX_HOME" \
    "$NVIDIA_CODEX_NPM_PREFIX" \
    "$TARGET_HOME/.local/bin"

  acc_install_main_codex_runtime "$NVIDIA_CODEX_NPM_PREFIX"

  # Generate model catalog for TUI reasoning shortcuts.
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${NVIDIA_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$NVIDIA_CODEX_HOME" "$NVIDIA_CODEX_MODEL"

  write_nvidia_config_toml "$NVIDIA_CODEX_HOME"
  write_nvidia_wrapper
  write_nvidia_plain_wrapper

  install_nvidia_responses_proxy
  nvidia_api_key_notice
}

# nvidia_proxy_host_is_loopback — fail closed unless NVIDIA_CODEX_PROXY_HOST is
# a loopback address. The proxy forwards the client's NVIDIA API key bearer
# header, so binding it to anything but 127.0.0.1 / ::1 / localhost would
# expose that traffic to the network; the proxy script enforces the same rule
# at runtime, and this guard stops a non-loopback host from ever reaching the
# generated systemd unit or Codex config.
#
# Parameters: none (uses NVIDIA_CODEX_PROXY_HOST).
# Returns: 0 for a loopback host, 1 (with a message) for anything else,
#   including an empty value.
nvidia_proxy_host_is_loopback() {
  local host="${NVIDIA_CODEX_PROXY_HOST:-}"
  host="${host#\"}"
  host="${host%\"}"
  host="${host#[}"
  host="${host%]}"
  case "${host,,}" in
    127.0.0.1|::1|localhost)
      return 0
      ;;
    *)
      msg "nvidia: refusing NVIDIA_CODEX_PROXY_HOST='${NVIDIA_CODEX_PROXY_HOST:-}' — the Responses->Chat proxy must bind loopback only (127.0.0.1, ::1, localhost)" >&2
      return 1
      ;;
  esac
}

# NVIDIA proxy upstream allowlist (fail closed). The Responses->Chat proxy
# forwards the client's NVIDIA API key Authorization Bearer header to
# NVIDIA_PROXY_UPSTREAM, so only the NVIDIA integrate API may be configured as
# the upstream. Any other value — another host, a look-alike host such as
# integrate.api.nvidia.com.evil.com, a userinfo trick, a non-https scheme, a
# local path — is rejected before the systemd unit is written. An empty
# NVIDIA_CODEX_BASE_URL resolves to the default upstream.
NVIDIA_PROXY_UPSTREAM_DEFAULT="https://integrate.api.nvidia.com/v1"
NVIDIA_PROXY_UPSTREAM_ALLOWLIST=("https://integrate.api.nvidia.com/")

# nvidia_proxy_upstream_resolve_value — normalize $1 (or NVIDIA_CODEX_BASE_URL
# when $1 is empty) to the checked upstream value: trailing slashes stripped,
# empty replaced by the default.
#
# Parameters: $1 - optional raw upstream value.
# Returns: 0 and the normalized value on stdout.
nvidia_proxy_upstream_resolve_value() {
  local url="${1:-}"
  [ -z "$url" ] && url="${NVIDIA_CODEX_BASE_URL:-}"
  [ -z "$url" ] && url="$NVIDIA_PROXY_UPSTREAM_DEFAULT"
  while [[ "$url" == */ ]]; do
    url="${url%/}"
  done
  printf '%s\n' "$url"
}

# nvidia_proxy_upstream — print the effective proxy upstream base URL (empty
# NVIDIA_CODEX_BASE_URL yields the default).
#
# Parameters: none (uses NVIDIA_CODEX_BASE_URL).
# Returns: 0 and the normalized upstream on stdout.
nvidia_proxy_upstream() {
  nvidia_proxy_upstream_resolve_value ""
}

# nvidia_proxy_upstream_allowed — fail closed unless the upstream is
# allowlisted. The proxy script enforces the same allowlist at runtime, and
# this guard stops a non-allowlisted NVIDIA_CODEX_BASE_URL from ever reaching
# the generated systemd unit.
#
# Parameters: $1 - optional upstream URL to check (default NVIDIA_CODEX_BASE_URL;
#   empty checks the default).
# Returns: 0 when allowlisted, 1 (with a message) for anything else.
nvidia_proxy_upstream_allowed() {
  local url
  url="$(nvidia_proxy_upstream_resolve_value "${1:-}")"
  local base prefix
  for prefix in "${NVIDIA_PROXY_UPSTREAM_ALLOWLIST[@]}"; do
    base="${prefix%/}"
    if [ "$url" = "$base" ] || [[ "$url" == "$base"/* ]]; then
      return 0
    fi
  done
  msg "nvidia: refusing proxy upstream '${1:-${NVIDIA_CODEX_BASE_URL:-}}' — NVIDIA_PROXY_UPSTREAM must be allowlisted (${NVIDIA_PROXY_UPSTREAM_ALLOWLIST[*]})" >&2
  return 1
}

# install_nvidia_responses_proxy — Install the Responses->Chat bridge script and
# its user service, then enable it. Codex (>=0.116) speaks only the Responses API
# and NVIDIA's build endpoint speaks only Chat Completions, so this local proxy
# translates between them; the NVIDIA Codex config targets it instead of the raw
# endpoint. Idempotent and root-optional (systemd --user). Fails closed when
# NVIDIA_CODEX_PROXY_HOST is not loopback or when NVIDIA_CODEX_BASE_URL is not
# upstream-allowlisted (the proxy forwards the API key bearer, so a
# non-allowlisted upstream must never reach the generated unit).
install_nvidia_responses_proxy() {
  local share_dir="$TARGET_HOME/.local/share/agent_command_center"
  local proxy_binary="$share_dir/nvidia-responses-proxy"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local service_file="$systemd_dir/$NVIDIA_CODEX_PROXY_SERVICE"
  local upstream

  nvidia_proxy_host_is_loopback || return 1
  nvidia_proxy_upstream_allowed || return 1
  upstream="$(nvidia_proxy_upstream)"
  msg "Installing NVIDIA Responses->Chat proxy service (${NVIDIA_CODEX_PROXY_SERVICE} on ${NVIDIA_CODEX_PROVIDER_BASE_URL} -> ${upstream})"
  run_as_target mkdir -p "$share_dir" "$systemd_dir"
  acc_install_rust_tool nvidia-responses-proxy "$proxy_binary" || return 1

  # Remove the Python proxy that earlier versions installed.
  run_as_target rm -f "$share_dir/nvidia_responses_proxy.py"
  run_as_target tee "$service_file" >/dev/null <<EOF
[Unit]
Description=NVIDIA Codex Responses->Chat translating proxy (na/nvi)
After=network-online.target

[Service]
Type=simple
Environment=NVIDIA_PROXY_UPSTREAM=${upstream}
Environment=NVIDIA_PROXY_HOST=${NVIDIA_CODEX_PROXY_HOST}
Environment=NVIDIA_PROXY_PORT=${NVIDIA_CODEX_PROXY_PORT}
ExecStart=${proxy_binary}
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF

  if declare -F reload_systemd_daemon >/dev/null 2>&1; then
    reload_systemd_daemon
  else
    run_as_target systemctl --user daemon-reload 2>/dev/null || true
  fi
  if declare -F user_unit_is_current >/dev/null && user_unit_is_current "$NVIDIA_CODEX_PROXY_SERVICE" --now; then
    return 0
  fi
  run_as_target systemctl --user enable --now "$NVIDIA_CODEX_PROXY_SERVICE" 2>/dev/null \
    || msg "Could not enable $NVIDIA_CODEX_PROXY_SERVICE now; it starts on next login (or the na launcher starts it on demand)"
}

# nvidia_api_key_notice — remind the user to populate the NVIDIA API key
# in the project repo `.env` before the NVIDIA Codex agent can talk to the
# API. Surfaced through the shared installer `msg` channel so it appears in the
# install log and the end-of-run notes.
nvidia_api_key_notice() {
  local env_file
  env_file="$(_nvidia_env_file)"
  msg "NOTE: The NVIDIA Codex agent (${NVIDIA_CODEX_COMMAND}/${NVIDIA_CODEX_PLAIN_COMMAND}) needs an NVIDIA API key."
  msg "      Add a line 'NVIDIA_API_KEY=nvapi-...' to: ${env_file}"
  msg "      (or export NVIDIA_API_KEY in your shell). Until then, ${NVIDIA_CODEX_COMMAND} will refuse to reach NVIDIA."
}
# Emit part 1 of the _write_nvidia_wrapper_emit_launcher heredoc content.
_shpart__write_nvidia_wrapper_emit_launcher_0() {
  cat <<ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_0
#!/usr/bin/env bash
set -euo pipefail

# Direct nvidia use joins ACC's persistent tmux-session path.  The marker
# is set by raw-launch so the wrapper recreated inside tmux runs native.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind nvidia -- "\$0" "\$@"
  fi
fi
if [ "\${ACC_SESSION_RUN:-0}" != 1 ] && [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind nvidia -- "\$0" "\$@"
fi

export CODEX_HOME="${NVIDIA_CODEX_HOME}"
$(declare -f ensure_nvidia_cwd_trusted)
export ACC_LABEL="\${ACC_LABEL:-NVIDIA}"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-$NVIDIA_CODEX_TTS_VOICE}"
export ACC_MODEL_NAME="\${ACC_MODEL_NAME:-$NVIDIA_CODEX_MODEL}"

# Ensure the Responses->Chat proxy is up (Codex speaks the Responses API; the
# NVIDIA build endpoint speaks only Chat Completions). Starting an already-active
# unit is a harmless no-op; the check avoids the systemctl call on the hot path.
if ! (exec 3<>/dev/tcp/$NVIDIA_CODEX_PROXY_HOST/$NVIDIA_CODEX_PROXY_PORT) 2>/dev/null; then
  systemctl --user start "$NVIDIA_CODEX_PROXY_SERVICE" 2>/dev/null || true
fi

# Load the NVIDIA API key from the project repo .env when not already set.
nvidia_env_file="\${NVIDIA_CODEX_ENV_FILE:-$env_file}"
if [ -z "\${NVIDIA_API_KEY:-}" ] && [ -f "\$nvidia_env_file" ]; then
  key_line="\$(grep -E '^[[:space:]]*NVIDIA_API_KEY=' "\$nvidia_env_file" 2>/dev/null | tail -n1 || true)"
  if [ -n "\$key_line" ]; then
    key_val="\${key_line#*=}"
    key_val="\${key_val%\$'\r'}"
    key_val="\${key_val#[\"']}"
    key_val="\${key_val%[\"']}"
    export NVIDIA_API_KEY="\$key_val"
  fi
fi
if [ -z "\${NVIDIA_API_KEY:-}" ]; then
  printf 'na: NVIDIA_API_KEY is not set. Add it to %s or export it before running na.\n' "\$nvidia_env_file" >&2
  exit 1
fi

tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="nvidia-\$\$-\$(date +%s)-\${RANDOM:-0}"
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
$(declare -f ensure_nvidia_cwd_trusted)
$(declare -f drain_qwen_terminal_input)
$(declare -f restore_qwen_terminal)
$(declare -f sanitize_qwen_followup)
$(declare -f consume_qwen_escape_sequence)
ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_0
}

# Emit part 2 of the _write_nvidia_wrapper_emit_launcher heredoc content.
_shpart__write_nvidia_wrapper_emit_launcher_1() {
  cat <<ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_1
$(declare -f append_qwen_followup_char)
$(emit_qwen_followup_python_helpers)
$(declare -f read_qwen_followup)

ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_1
}

# Emit part 3 of the _write_nvidia_wrapper_emit_launcher heredoc content.
_shpart__write_nvidia_wrapper_emit_launcher_2() {
  cat <<ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_2
# Restore terminal modes when attached to a TTY.
restore_terminal_if_tty() {
  if [ -t 2 ]; then
    restore_qwen_terminal
  fi
}

# Register the current NVIDIA agent run with the tracker.
start_agent_tracking() {
  if [ -x "\$tracker" ] && [ "\${ACC_SKIP_TRACKER:-0}" != 1 ]; then
    "\$tracker" start --quiet --token "\$agent_run_id" --label "\$ACC_LABEL" --kind nvidia --pid "\$\$" --cwd "\$PWD" --command "$NVIDIA_CODEX_COMMAND \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\$CODEX_HOME" --model-name "\$ACC_MODEL_NAME" --project-path "\${ACC_PROJECT_PATH:-}" --project-name "\${ACC_AGENT_PROJECT_NAME:-}" --instance-number "\${ACC_INSTANCE:-}" --agent-display "\${ACC_DISPLAY:-NVIDIA}" --queue-id "\${ACC_QUEUE_ID:-}" --followup-chain "\${ACC_FOLLOWUP_CHAIN:-}" || true
    tracking_active=1
  fi
}

# Close the current NVIDIA agent tracker record.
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

# Run the interactive NVIDIA follow-up loop after a completed run.
prompt_for_followup() {
  local session_id followup
  if ! should_prompt_for_followup "\$@"; then
    return 0
  fi
  if [ "\${NVIDIA_CODEX_WAIT_FOR_FOLLOWUP:-1}" != "1" ] || { [ -z "\${ACC_QUEUE_ID:-}" ] && [ "\${ACC_FOLLOWUP_CHAIN:-}" != "1" ]; } || [ ! -t 0 ] || [ ! -t 2 ] || [ ! -x "\$tracker" ]; then
    return 0
  fi
  session_id="\$("\$tracker" latest-session-id --kind nvidia --cwd "\$PWD" --codex-home "\$CODEX_HOME" 2>/dev/null || true)"
  if [ -z "\$session_id" ]; then
    return 0
  fi
  restore_terminal_if_tty
  printf '\nType a prompt to continue this NVIDIA session. Empty input exits.\n' >&2
  printf 'na follow-up> ' >&2
  if followup="\$(read_qwen_followup)"; then
    restore_terminal_if_tty
    if [ -n "\$followup" ]; then
      ACC_FOLLOWUP_CHAIN=1 ACC_QUEUE_ID= exec "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_LAUNCHER_COMMAND" resume "\$session_id" "\$followup"
    fi
  else
    restore_terminal_if_tty
  fi
  return 0
}

trap 'status=\$?; finish_agent_tracking "\$status"; restore_terminal_if_tty; exit "\$status"' EXIT
trap ':' INT
trap 'status=143; finish_agent_tracking "\$status"; restore_terminal_if_tty; exit "\$status"' TERM

# Launch the NVIDIA Codex CLI under tracking and wait for it to exit.
# Runs codex in the foreground (a subshell that clears the INT trap and execs)
# so the interactive TUI keeps ownership of the terminal, mirroring the Local
ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_2
}

# Emit part 4 of the _write_nvidia_wrapper_emit_launcher heredoc content.
_shpart__write_nvidia_wrapper_emit_launcher_3() {
  cat <<ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_3
# Codex wrapper's normal launch path.
run_nvidia_codex() {
  start_agent_tracking "\$@"
  ensure_nvidia_cwd_trusted
  local status
  set +e
  (
    trap - INT
    exec "$NVIDIA_CODEX_NPM_PREFIX/bin/codex" \\
      -c model_provider="$NVIDIA_CODEX_PROVIDER" \\
      -c 'model="$NVIDIA_CODEX_MODEL"' \\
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

ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_3
}

# Emit part 5 of the _write_nvidia_wrapper_emit_launcher heredoc content.
_shpart__write_nvidia_wrapper_emit_launcher_4() {
  cat <<ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_4
set +e
run_nvidia_codex "\$@"
status=\$?
set -e
restore_terminal_if_tty
if [ "\$status" -eq 0 ]; then
  prompt_for_followup "\$@"
fi
restore_terminal_if_tty
exit "\$status"
ACC_HD__WRITE_NVIDIA_WRAPPER_EMIT_LAUNCHER_4
}

# Emit the tracked nvidia launcher script via the install tee heredoc.
_write_nvidia_wrapper_emit_launcher() {
  {
    _shpart__write_nvidia_wrapper_emit_launcher_0
    _shpart__write_nvidia_wrapper_emit_launcher_1
    _shpart__write_nvidia_wrapper_emit_launcher_2
    _shpart__write_nvidia_wrapper_emit_launcher_3
    _shpart__write_nvidia_wrapper_emit_launcher_4
  } |   run_as_target tee "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_LAUNCHER_COMMAND" >/dev/null
}


# write_nvidia_wrapper — Generate the isolated tracked NVIDIA launcher.
#   Installed under NVIDIA_CODEX_LAUNCHER_COMMAND (not `na`): the user-facing
#   `na` command is the shared dispatcher front-end (generated in
#   codex_agent_tracker.sh), which execs this launcher for the `nvidia` kind.
#   That mirrors the `qa` -> `qwen` split so prompt joining, default `/goal`, and
#   `-l/-m/-h` reasoning selection are handled once by the dispatcher rather than
#   duplicated here. Idempotent and non-destructive: only (re)writes the launcher.
# Native model defaults use config so an explicit CLI --model can override them.
write_nvidia_wrapper() {
  local env_file
  env_file="$(_nvidia_env_file)"
  _write_nvidia_wrapper_emit_launcher
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_LAUNCHER_COMMAND"
}

# write_nvidia_plain_wrapper — Generate the plain, un-tracked `nvi`
#   launcher into the same NVIDIA Codex home. Mirrors the plain `codex`
#   wrapper: no tracker, no follow-up, just the NVIDIA profile.
write_nvidia_plain_wrapper() {
  local env_file
  env_file="$(_nvidia_env_file)"
  run_as_target tee "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_PLAIN_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail

acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind nvidia -- "\$0" "\$@"
  fi
fi
if [ "\${ACC_SESSION_RUN:-0}" != 1 ] && [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind nvidia -- "\$0" "\$@"
fi

export CODEX_HOME="${NVIDIA_CODEX_HOME}"
$(declare -f ensure_nvidia_cwd_trusted)

# Ensure the Responses->Chat proxy is up before launching (see the tracked
# launcher for why). Starting an already-active unit is a harmless no-op.
if ! (exec 3<>/dev/tcp/$NVIDIA_CODEX_PROXY_HOST/$NVIDIA_CODEX_PROXY_PORT) 2>/dev/null; then
  systemctl --user start "$NVIDIA_CODEX_PROXY_SERVICE" 2>/dev/null || true
fi

nvidia_env_file="\${NVIDIA_CODEX_ENV_FILE:-$env_file}"
if [ -z "\${NVIDIA_API_KEY:-}" ] && [ -f "\$nvidia_env_file" ]; then
  key_line="\$(grep -E '^[[:space:]]*NVIDIA_API_KEY=' "\$nvidia_env_file" 2>/dev/null | tail -n1 || true)"
  if [ -n "\$key_line" ]; then
    key_val="\${key_line#*=}"
    key_val="\${key_val%\$'\r'}"
    key_val="\${key_val#[\"']}"
    key_val="\${key_val%[\"']}"
    export NVIDIA_API_KEY="\$key_val"
  fi
fi
if [ -z "\${NVIDIA_API_KEY:-}" ]; then
  printf 'nvi: NVIDIA_API_KEY is not set. Add it to %s or export it before running nvi.\n' "\$nvidia_env_file" >&2
  exit 1
fi

ensure_nvidia_cwd_trusted
exec "$NVIDIA_CODEX_NPM_PREFIX/bin/codex" \\
  -c model_provider="$NVIDIA_CODEX_PROVIDER" \\
  -c 'model="$NVIDIA_CODEX_MODEL"' \\
  "\$@"
EOF
  run_as_target chmod +x "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_PLAIN_COMMAND"
}

# setup_nvidia_notify_hook — Component entry point. Full install on a clean
#   machine; existing installations realign their runtime to main before the
#   non-destructive config and launcher refresh.
setup_nvidia_notify_hook() {
  if [ -d "$NVIDIA_CODEX_HOME" ]; then
    acc_install_main_codex_runtime "$NVIDIA_CODEX_NPM_PREFIX"
    refresh_nvidia_notify_hook
  else
    install_nvidia_codex_cli
  fi
}

# refresh_nvidia_notify_hook — Refresh config + launchers without wiping
#   the user's existing NVIDIA sessions.
refresh_nvidia_notify_hook() {
  if [ ! -d "$NVIDIA_CODEX_HOME" ]; then
    return 0
  fi
  write_nvidia_config_toml "$NVIDIA_CODEX_HOME"
  regenerate_nvidia_model_catalog "$NVIDIA_CODEX_HOME" "$NVIDIA_CODEX_MODEL"
  write_nvidia_wrapper
  write_nvidia_plain_wrapper
  install_nvidia_responses_proxy
  nvidia_api_key_notice
}

# regenerate_nvidia_model_catalog — Rebuild the TUI reasoning-shortcut catalog.
regenerate_nvidia_model_catalog() {
  local codex_home="${1:-$NVIDIA_CODEX_HOME}"
  local model="${2:-$NVIDIA_CODEX_MODEL}"
  local model_catalog_script="$ACC_DIR/scripts/generate_model_catalog.py"
  run_as_target env \
    INSTALLATION_SCRIPTS_DIR="${INSTALLATION_SCRIPTS_DIR:-}" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_CONTEXT_WINDOW="${NVIDIA_CODEX_CONTEXT_WINDOW:-131072}" \
    python3 "$model_catalog_script" "$codex_home" "$model"
}

# detect_nvidia_notify_hook — Report installed when the runtime home exists.
detect_nvidia_notify_hook() {
  [ -d "$NVIDIA_CODEX_HOME" ] || [ -x "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_LAUNCHER_COMMAND" ]
}

# uninstall_nvidia_notify_hook — Remove the isolated runtime and launchers.
#   The `na` front-end itself is owned by the shared dispatcher command loop
#   (codex_agent_tracker.sh); here we only remove the NVIDIA-owned launchers.
uninstall_nvidia_notify_hook() {
  run_as_target systemctl --user disable --now "$NVIDIA_CODEX_PROXY_SERVICE" 2>/dev/null || true
  run_as_target rm -f \
    "$TARGET_HOME/.config/systemd/user/$NVIDIA_CODEX_PROXY_SERVICE" \
    "$TARGET_HOME/.local/share/agent_command_center/nvidia-responses-proxy" \
    "$TARGET_HOME/.local/share/agent_command_center/nvidia_responses_proxy.py"
  if declare -F reload_systemd_daemon >/dev/null 2>&1; then
    reload_systemd_daemon
  else
    run_as_target systemctl --user daemon-reload 2>/dev/null || true
  fi
  run_as_target rm -rf "$NVIDIA_CODEX_HOME" "$NVIDIA_CODEX_NPM_PREFIX"
  run_as_target rm -f \
    "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_LAUNCHER_COMMAND" \
    "$TARGET_HOME/.local/bin/$NVIDIA_CODEX_PLAIN_COMMAND"
}
