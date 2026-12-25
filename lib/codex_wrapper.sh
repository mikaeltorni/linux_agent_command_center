#!/usr/bin/env bash
# Install the tracking-aware `codex` launcher owned by Agent Command Center.

# install_generated_launcher lives in a sibling lib. Source it here, guarded, so
# this file stays usable on its own (tests source it directly) without redefining
# the helper when install_standalone.sh has already loaded every lib.
if ! declare -F install_generated_launcher >/dev/null 2>&1; then
  # shellcheck source=/dev/null
  source "${BASH_SOURCE[0]%/*}/generated_launcher.sh"
fi

# acc_wait_for_cli is embedded into the generated launcher with declare -f, so
# it must be defined here whether or not install_standalone.sh loaded it first.
if ! declare -F acc_wait_for_cli >/dev/null 2>&1; then
  # shellcheck source=/dev/null
  source "${BASH_SOURCE[0]%/*}/cli_wait.sh"
fi

# install_tracking_codex_wrapper - generate ~/.local/bin/codex (and codex1..codex9).
#
# The launcher routes a bare `codex` through ACC's tracked launch path and then
# execs the raw npm binary. It is installed atomically, so an interrupted run can
# never leave a truncated file shadowing the real CLI on PATH. The numbered
# account launchers are generated alongside it so they can never go missing
# while `codex` itself is installed.
#
# Returns: 0 when the launcher was installed; 1 when the raw CLI is missing or
#   the launcher could not be written.
install_tracking_codex_wrapper() {
  local raw_codex="$TARGET_HOME/.local/share/linux_codex_claude_code_setup/npm/bin/codex"
  [ -x "$raw_codex" ] || { msg "Raw Codex CLI is unavailable; skipping tracking wrapper"; return 1; }
  require_cli_wait_guard || return 1
  install_codex_account_launchers || true
  install_generated_launcher "$TARGET_HOME/.local/bin/codex" <<EOF
#!/usr/bin/env bash
set -euo pipefail
$(declare -f acc_wait_for_cli)
# Wait out an in-flight CLI swap before anything else, so a launch during an
# auto-update neither dies with exit 127 nor records a doomed tracker session.
acc_wait_for_cli "$raw_codex"
# Direct codex use joins ACC's persistent tmux-session path.  The marker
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
    exec "\$acc_dispatcher" raw-launch --kind codex -- "\$0" "\$@"
  fi
fi
if [ "\${ACC_SESSION_RUN:-0}" != 1 ] && [ "\${ACC_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind codex -- "\$0" "\$@"
fi
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="codex-\$\$-\$(date +%s)-\${RANDOM:-0}"
tracking_active=0
# Nested launch guard: ACC_RUN_ID is only ever exported by an agent
# wrapper, so finding one already set means this process was spawned from
# inside a live agent session.  Tracking it would register a second agent
# under the parent's inherited label/model/project and announce "done" for
# the parent while it is still working.
if [ -n "\${ACC_RUN_ID:-}" ]; then
  export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
fi
export ACC_RUN_ID="\$agent_run_id"
export CODEX__TTS_VOICE="\${CODEX__TTS_VOICE:-\${CODEX_TTS_VOICE:-af_aoede}}"
if [ -x "\$tracker" ] && [ "\${ACC_SKIP_TRACKER:-0}" != 1 ]; then
  "\$tracker" start --quiet --token "\$agent_run_id" --label "\${ACC_LABEL:-Codex Agent}" --kind codex --pid "\$\$" --cwd "\$PWD" --command "codex \$*" --voice "\$CODEX__TTS_VOICE" --codex-home "\${CODEX_HOME:-\$HOME/.codex}" --model-name "\${ACC_MODEL_NAME:-}" --project-path "\${ACC_PROJECT_PATH:-}" --project-name "\${ACC_AGENT_PROJECT_NAME:-}" --completion-message "\${ACC_COMPLETION_MESSAGE:-}" --instance-number "\${ACC_INSTANCE:-}" --codex-instance "\${ACC_CODEX_INSTANCE:-}" --agent-display "\${ACC_DISPLAY:-Codex Agent}" --kitty-window-id "\${KITTY_WINDOW_ID:-}" --terminal-device "\${ACC_TERMINAL_DEVICE:-}" || true
  tracking_active=1
fi
# finish - report the raw Codex process exit status without masking it.
finish() { status=\$?; trap - EXIT; if [ "\$tracking_active" = 1 ] && [ -x "\$tracker" ]; then "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true; fi; exit "\$status"; }
trap finish EXIT
# Codex otherwise trims resume/resize replay to a terminal-dependent tail even
# when tmux retains the entire conversation. Match tmux's maximum: unlike
# zero, a positive budget also auto-loads older paginated history on resume.
# Inject before user arguments so explicit per-invocation overrides still work.
if [ "\$acc_informational_probe" != 1 ]; then
  set -- -c tui.terminal_resize_reflow_max_rows=2147483647 "\$@"
fi
"$raw_codex" "\$@"
EOF
}

# install_codex_account_launchers - generate ~/.local/bin/codex1..codex9.
#
# `codex2` is the raw-CLI sibling of `ca2`: it runs the tracked `codex` launcher
# against ChatGPT account instance 2 for that one invocation. It only exports
# ACC_CODEX_INSTANCE, which the shared resolver already honors
# (resolve_selected_instance -> CODEX_HOME), so scripts, benchmarks, and
# `codex resume` reach a specific login without a duplicated launch path and
# without touching the persisted default — `cat2` remains the way to change
# that default for later plain `codex` / `ca` runs.
#
# Returns: 0 when every launcher was installed; 1 when any one failed.
install_codex_account_launchers() {
  local instance_id status=0
  for instance_id in 1 2 3 4 5 6 7 8 9; do
    if ! install_generated_launcher "$TARGET_HOME/.local/bin/codex${instance_id}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
# codex${instance_id} - run the tracked Codex CLI on ChatGPT account instance ${instance_id}.
# Exported, never persisted: use cat${instance_id} to change the default account.
export ACC_CODEX_INSTANCE="${instance_id}"
acc_codex_launcher="\$HOME/.local/bin/codex"
if [ ! -x "\$acc_codex_launcher" ]; then
  printf 'acc: %s is missing; run the Agent Command Center installer.\n' "\$acc_codex_launcher" >&2
  exit 127
fi
exec "\$acc_codex_launcher" "\$@"
EOF
    then
      msg "Failed to install codex${instance_id} account launcher"
      status=1
    fi
  done
  return "$status"
}

# install_qwen3_8_27b_model - configure ACC coding models through their owner.
# Interactive runs open the repeatable model screen; when this optional component
# is explicitly selected, automated runs add Qwen4-35B-A3B as the main model while
# preserving separately selected custom models. The owner catalog keeps Qwen off
# by default and available for this opt-in path.
# Parameters: none.
# Returns: 0 when the delegated model install succeeds, or its non-zero status.
install_qwen3_8_27b_model() {
  printf 'parameters=none\n' >&2
  msg "Configuring Agent Command Center models through linux_lmstudio_local_agents"
  if [ ! -f "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    INSTALLER_AUTH=1 ensure_linked_repository \
      "LM Studio local-agents" "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR" \
      "$ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL" || { printf '1\n' >&2; return 1; }
  fi
  local catalog="$TARGET_HOME/.config/lmstudio-local-agents/configs/lmstudio/model-profiles.json"
  local status=0
  if [ ! -f "$catalog" ] || ! python3 - "$catalog" <<'PY'
import json, sys
try:
    profiles = json.load(open(sys.argv[1], encoding="utf-8")).get("profiles", [])
except (OSError, ValueError):
    raise SystemExit(1)
raise SystemExit(0 if any(
    p.get("id") == "qwen4-35b-a3b" and p.get("default_install") for p in profiles
) else 1)
PY
  then
    LMLA_ADD_MODELS=qwen4-35b-a3b LMLA_MAIN_MODEL=qwen4-35b-a3b \
      run_lmstudio_local_agents_installer --select models || status=$?
  else
    run_lmstudio_local_agents_installer --select models || status=$?
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# configure_acc_models — open the LM Studio owner's full A/E/G/S model screen.
# It only persists the catalog selection; install_qwen3_8_27b_model applies it.
configure_acc_models() {
  if [ ! -f "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    INSTALLER_AUTH=1 ensure_linked_repository \
      "LM Studio local-agents" "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR" \
      "$ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL" || return 1
  fi
  [ -f "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ] || return 2
  bash "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" --configure-component models
}
