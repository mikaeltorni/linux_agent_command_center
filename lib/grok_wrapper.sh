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

install_tracking_grok_wrapper() {
  local raw_grok="$TARGET_HOME/.grok/bin/grok"
  [ -x "$raw_grok" ] || { msg "Raw Grok CLI is unavailable; skipping tracking wrapper"; return 1; }
  run_as_target mkdir -p "$TARGET_HOME/.local/bin"
  run_as_target rm -f "$TARGET_HOME/.local/bin/grok"
  run_as_target tee "$TARGET_HOME/.local/bin/grok" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
# Direct grok use joins ACC's tracked launch path. The marker is set by
# raw-launch so the re-executed command never recurses back into ACC.
acc_dispatcher="\$HOME/.local/bin/agent-command-center"
if [ "\${AGENT_COMMAND_CENTER_SESSION_RUN:-0}" != 1 ] && [ "\${AGENT_COMMAND_CENTER_RAW_LAUNCH:-0}" != 1 ] && [ -x "\$acc_dispatcher" ]; then
  exec "\$acc_dispatcher" raw-launch --kind grok -- "\$0" "\$@"
fi
tracker="\$HOME/.local/bin/codex-agent-tracker"
agent_run_id="grok-\$\$-\$(date +%s)-\${RANDOM:-0}"
export CODEX_AGENT_RUN_ID="\$agent_run_id"
export GROK_TTS_VOICE="\${GROK_TTS_VOICE:-\${CODEX__TTS_VOICE:-af_kore}}"
export CODEX__TTS_VOICE="\$GROK_TTS_VOICE"
if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]; then
  "\$tracker" start --quiet --token "\$agent_run_id" --label "\${CODEX_AGENT_LABEL:-Grok Agent}" --kind grok --pid "\$\$" --cwd "\$PWD" --command "grok \$*" --voice "\$GROK_TTS_VOICE" --codex-home "\${CODEX_HOME:-\$HOME/.grok}" --model-name "\${CODEX_AGENT_MODEL_NAME:-}" --project-path "\${CODEX_AGENT_PROJECT_PATH:-}" --project-name "\${CODEX_AGENT_PROJECT_NAME:-}" --completion-message "\${CODEX_AGENT_COMPLETION_MESSAGE:-}" --instance-number "\${CODEX_AGENT_INSTANCE:-}" --agent-display "\${CODEX_AGENT_DISPLAY:-Grok Agent}" --kitty-window-id "\${KITTY_WINDOW_ID:-}" --terminal-device "\${CODEX_AGENT_TERMINAL_DEVICE:-}" || true
fi
# finish - report the raw Grok process exit status without masking it.
finish() { status=\$?; trap - EXIT; [ ! -x "\$tracker" ] || "\$tracker" finish --quiet --token "\$agent_run_id" --status "\$status" || true; exit "\$status"; }
trap finish EXIT
# --permission-mode bypassPermissions mirrors AGENT_TYPES["grok"]["args"] so
# delegated subagents inherit non-interactive approval instead of nested prompts.
# It is added idempotently: ACC front-ends (ga/gr) already inject it via
# AGENT_TYPES, so skip it there to avoid a duplicate-argument error; bare
# `grok` invocations (which never pass through launch_agent) still get it.
grok_extra_args=""
for _grok_arg in "\$@"; do
  [ "\$_grok_arg" = "--permission-mode" ] && grok_extra_args="set"
done
if [ "\$grok_extra_args" != "set" ]; then
  set -- --permission-mode bypassPermissions "\$@"
fi
"$raw_grok" "\$@"
EOF
  run_as_target chmod 0755 "$TARGET_HOME/.local/bin/grok"
}

