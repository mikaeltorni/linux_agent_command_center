#!/usr/bin/env bash
# Install the tracking-aware `grok` launcher owned by Agent Command Center.
#
# The upstream Grok binary (~/.grok/bin/grok) is a native TUI that does not
# talk to ACC on its own. The ga/gr/gra/gac front-ends already route through
# ACC, but a bare `grok` invoked by the user would otherwise bypass it (no
# lifecycle TTS, no monitor row, no phrase-automation integration). This
# wrapper makes every `grok` invocation join ACC's tracked launch path the same
# way the `codex` wrapper does: it execs `agent-command-center raw-launch
# --kind grok`, which runs Grok directly as a plain interactive instance (Grok
# is excluded from TMUX_WRAP_KINDS) bracketed by tracker start/finish.

# install_generated_launcher lives in a sibling lib. Source it here, guarded, so
# this file stays usable on its own (tests source it directly) without redefining
# the helper when install_standalone.sh has already loaded every lib.
if ! declare -F install_generated_launcher >/dev/null 2>&1; then
  # shellcheck source=/dev/null
  source "${BASH_SOURCE[0]%/*}/generated_launcher.sh"
fi
# Emit the tracked grok launcher script via the generated launcher heredoc.
_install_tracking_grok_wrapper_emit() {
  {
    _install_tracking_grok_wrapper_part_0
    _install_tracking_grok_wrapper_part_1
  } |   install_generated_launcher "$TARGET_HOME/.local/bin/grok"
}

# Emit part 1 of the tracked grok launcher heredoc.
_install_tracking_grok_wrapper_part_0() {
  cat <<EOF
#!/usr/bin/env bash
set -euo pipefail
# Direct grok use joins ACC's tracked launch path. The marker is set by
# raw-launch so the re-executed command never recurses back into ACC.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
acc_informational_probe=0
for acc_arg in "\$@"; do
  [ "\$acc_arg" = -- ] && break
  case "\$acc_arg" in -h|--help|-V|--version) acc_informational_probe=1; break ;; esac
done
if [ "\$acc_informational_probe" = 1 ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
  if [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
    exec "\$acc_dispatcher" raw-launch --kind grok -- "\$0" "\$@"
  fi
fi
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind grok -- "\$0" "\$@"
fi
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="grok-\$\$-\$(date +%s)-\${RANDOM:-0}"
# ACC hands its immediate wrapper child a one-use ownership token. Keep that
# registered token so native prompt/Stop hooks address the same tracker row.
# Consume the marker before the native CLI runs: a nested Grok must still be
# suppressed even when it inherits SESSION_RUN or RAW_LAUNCH from its parent.
if [ -n "\${ACC_GROK_WRAPPER_RUN_ID:-}" ] \
  && [ "\${ACC_GROK_WRAPPER_RUN_ID:-}" = "\${CODEX_AGENT_RUN_ID:-}" ]; then
  agent_run_id="\$CODEX_AGENT_RUN_ID"
elif [ -n "\${CODEX_AGENT_RUN_ID:-}" ]; then
  export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1
fi
unset ACC_GROK_WRAPPER_RUN_ID
export CODEX_AGENT_RUN_ID="\$agent_run_id"
export GROK_TTS_VOICE="\${GROK_TTS_VOICE:-\${CODEX__TTS_VOICE:-af_kore}}"
export CODEX__TTS_VOICE="\$GROK_TTS_VOICE"
track_lifecycle=0
if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ] \
  && [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] \
  && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ]; then
EOF
}

# Emit part 2 of the tracked grok launcher heredoc.
_install_tracking_grok_wrapper_part_1() {
  cat <<ACC_GROK_PART_1
  track_lifecycle=1
  "\$tracker" start --quiet --token "\$agent_run_id" --label "\${CODEX_AGENT_LABEL:-Grok Agent}" --kind grok --pid "\$\$" --cwd "\$PWD" --command "grok \$*" --voice "\$GROK_TTS_VOICE" --codex-home "\${CODEX_HOME:-\$HOME/.grok}" --model-name "\${CODEX_AGENT_MODEL_NAME:-}" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --completion-message "\${CODEX_AGENT_COMPLETION_MESSAGE:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Grok Agent}" --kitty-window-id "\${KITTY_WINDOW_ID:-}" --terminal-device "\${CODEX_AGENT_TERMINAL_DEVICE:-}" || true
fi
# finish - report the raw Grok process exit status without masking it.
finish() {
  status=\$?
  trap - EXIT
  if [ "\$track_lifecycle" = 1 ] && [ -x "\$tracker" ]; then
    "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true
  fi
  exit "\$status"
}
trap finish EXIT
# ACC owns lifecycle tracking for launches carrying either marker above; the
# wrapper only tracks a genuinely standalone fallback so tmux launches do not
# create duplicate start/finish records.
grok_model_arg=""
for _grok_arg in "\$@"; do
  case "\$_grok_arg" in
    -m|--model|--model=*) grok_model_arg="set"; break ;;
  esac
done
if [ "\$grok_model_arg" != "set" ] && [ -n "\${GROK_CODEX_MODEL:-}" ]; then
  set -- --model "\$GROK_CODEX_MODEL" "\$@"
fi
# --permission-mode bypassPermissions mirrors AGENT_TYPES["grok"]["args"] so
# delegated subagents inherit non-interactive approval instead of nested prompts.
# It is added idempotently: ACC front-ends (ga/gr) already inject it via
# AGENT_TYPES, so skip it there to avoid a duplicate-argument error; bare
# Bare grok invocations (which never pass through launch_agent) still get it.
grok_extra_args=""
for _grok_arg in "\$@"; do
  [ "\$_grok_arg" = "--permission-mode" ] && grok_extra_args="set"
done
if [ "\$grok_extra_args" != "set" ]; then
  set -- --permission-mode bypassPermissions "\$@"
fi
"$raw_grok" "\$@"
ACC_GROK_PART_1
}



# install_tracking_grok_wrapper - generate ~/.local/bin/grok.
#
# The launcher routes a bare `grok` through ACC's tracked launch path and then
# execs the raw Grok binary. It is installed atomically, so an interrupted run
# can never leave a truncated file shadowing the real CLI on PATH.
#
# Parameters: none; TARGET_HOME identifies the installation target.
# Returns: 0 when installed, or nonzero when the native CLI or installation fails.
install_tracking_grok_wrapper() {
  local raw_grok="$TARGET_HOME/.grok/bin/grok"
  [ -x "$raw_grok" ] || { msg "Raw Grok CLI is unavailable; skipping tracking wrapper"; return 1; }
  _install_tracking_grok_wrapper_emit
}
