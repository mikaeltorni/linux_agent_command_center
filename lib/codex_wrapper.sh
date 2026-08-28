#!/usr/bin/env bash
# Install the tracking-aware `codex` launcher owned by Agent Command Center.

# install_generated_launcher lives in a sibling lib. Source it here, guarded, so
# this file stays usable on its own (tests source it directly) without redefining
# the helper when install_standalone.sh has already loaded every lib.
if ! declare -F install_generated_launcher >/dev/null 2>&1; then
  # shellcheck source=/dev/null
  source "${BASH_SOURCE[0]%/*}/generated_launcher.sh"
fi

# install_tracking_codex_wrapper - generate ~/.local/bin/codex.
#
# The launcher routes a bare `codex` through ACC's tracked launch path and then
# execs the raw npm binary. It is installed atomically, so an interrupted run can
# never leave a truncated file shadowing the real CLI on PATH.
#
# Returns: 0 when the launcher was installed; 1 when the raw CLI is missing or
#   the launcher could not be written.
install_tracking_codex_wrapper() {
  local raw_codex="$TARGET_HOME/.local/share/linux_codex_claude_code_setup/npm/bin/codex"
  [ -x "$raw_codex" ] || { msg "Raw Codex CLI is unavailable; skipping tracking wrapper"; return 1; }
  install_generated_launcher "$TARGET_HOME/.local/bin/codex" <<EOF
#!/usr/bin/env bash
set -euo pipefail
# Direct codex use joins ACC's persistent tmux-session path.  The marker
# is set by raw-launch so the wrapper recreated inside tmux runs native.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind codex -- "\$0" "\$@"
  fi
fi
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind codex -- "\$0" "\$@"
fi
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="codex-\$\$-\$(date +%s)-\${RANDOM:-0}"
tracking_active=0
# Nested launch guard: CODEX_AGENT_RUN_ID is only ever exported by an agent
# wrapper, so finding one already set means this process was spawned from
# inside a live agent session.  Tracking it would register a second agent
# under the parent's inherited label/model/project and announce "done" for
# the parent while it is still working.
if [ -n "\${CODEX_AGENT_RUN_ID:-}" ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
fi
export CODEX_AGENT_RUN_ID="\$agent_run_id"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-\${CODEX_TTS_VOICE:-af_bella}}"
if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]; then
  "\$tracker" start --quiet --token "\$agent_run_id" --label "\${CODEX_AGENT_LABEL:-Codex Agent}" --kind codex --pid "\$\$" --cwd "\$PWD" --command "codex \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\${CODEX_HOME:-\$HOME/.codex}" --model-name "\${CODEX_AGENT_MODEL_NAME:-}" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --completion-message "\${CODEX_AGENT_COMPLETION_MESSAGE:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Codex Agent}" --kitty-window-id "\${KITTY_WINDOW_ID:-}" --terminal-device "\${CODEX_AGENT_TERMINAL_DEVICE:-}" || true
  tracking_active=1
fi
# finish - report the raw Codex process exit status without masking it.
finish() { status=\$?; trap - EXIT; if [ "\$tracking_active" = 1 ] && [ -x "\$tracker" ]; then "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true; fi; exit "\$status"; }
trap finish EXIT
"$raw_codex" "\$@"
EOF
}

# install_qwen3_8_27b_model - configure ACC coding models through their owner.
# Interactive runs open the repeatable model screen; automated runs add Qwen3.8-27B
# without prompting. The owner profile installs Qwen3.8-27B as the named main model
# with startup enabled, while preserving any separately selected custom models.
install_qwen3_8_27b_model() {
  msg "Configuring Agent Command Center models through linux_lmstudio_local_agents"
  if [ ! -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    INSTALLER_AUTH=1 ensure_linked_repository \
      "LM Studio local-agents" "$LMSTUDIO_LOCAL_AGENTS_DIR" \
      "$LMSTUDIO_LOCAL_AGENTS_REPO_URL" || return 1
  fi
  local catalog="$TARGET_HOME/.config/lmstudio-local-agents/configs/lmstudio/model-profiles.json"
  if [ ! -f "$catalog" ] || ! python3 - "$catalog" <<'PY'
import json, sys
try:
    profiles = json.load(open(sys.argv[1], encoding="utf-8")).get("profiles", [])
except (OSError, ValueError):
    raise SystemExit(1)
raise SystemExit(0 if any(
    p.get("id") == "qwen3.8-27b" and p.get("default_install") for p in profiles
) else 1)
PY
  then
    LMSTUDIO_ADD_MODELS=qwen3.8-27b LMSTUDIO_MAIN_MODEL=qwen3.8-27b \
      run_lmstudio_local_agents_installer --select models
  else
    run_lmstudio_local_agents_installer --select models
  fi
}

# configure_acc_models — open the LM Studio owner's full A/E/G/S model screen.
# It only persists the catalog selection; install_qwen3_8_27b_model applies it.
configure_acc_models() {
  if [ ! -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    INSTALLER_AUTH=1 ensure_linked_repository \
      "LM Studio local-agents" "$LMSTUDIO_LOCAL_AGENTS_DIR" \
      "$LMSTUDIO_LOCAL_AGENTS_REPO_URL" || return 1
  fi
  [ -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ] || return 2
  bash "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" --configure-component models
}
