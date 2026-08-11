#!/usr/bin/env bash
# Install the tracking-aware `codex` launcher owned by Agent Command Center.

install_tracking_codex_wrapper() {
  local raw_codex="$TARGET_HOME/.local/share/linux_codex_claude_code_setup/npm/bin/codex"
  [ -x "$raw_codex" ] || { msg "Raw Codex CLI is unavailable; skipping tracking wrapper"; return 1; }
  run_as_target mkdir -p "$TARGET_HOME/.local/bin"
  run_as_target rm -f "$TARGET_HOME/.local/bin/codex"
  run_as_target tee "$TARGET_HOME/.local/bin/codex" >/dev/null <<EOF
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
  run_as_target chmod 0755 "$TARGET_HOME/.local/bin/codex"
}

# install_ornstein_model - configure ACC coding models through their owner.
# Interactive runs open the repeatable model screen; automated runs add Ornstein
# without prompting. Ornstein is installed and set as the named main model but is
# NOT autostarted (default_startup:false) — it stays idle until requested or
# turned on with LMSTUDIO_USE_ORNSTEIN=1, so it never holds VRAM by default.
install_ornstein_model() {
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
raise SystemExit(0 if any(p.get("default_install") for p in profiles) else 1)
PY
  then
    LMSTUDIO_ADD_MODELS=ornstein LMSTUDIO_MAIN_MODEL=ornstein \
      run_lmstudio_local_agents_installer --select models
  else
    run_lmstudio_local_agents_installer --select models
  fi
}

# configure_acc_models — open the LM Studio owner's full A/E/G/S model screen.
# It only persists the catalog selection; install_ornstein_model applies it.
configure_acc_models() {
  if [ ! -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    INSTALLER_AUTH=1 ensure_linked_repository \
      "LM Studio local-agents" "$LMSTUDIO_LOCAL_AGENTS_DIR" \
      "$LMSTUDIO_LOCAL_AGENTS_REPO_URL" || return 1
  fi
  [ -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ] || return 2
  bash "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" --configure-component models
}
