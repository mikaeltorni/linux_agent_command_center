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
tracker="\$HOME/.local/bin/codex-agent-tracker"
token="codex-\$\$-\$(date +%s)-\${RANDOM:-0}"
if [ -x "\$tracker" ] && [ "\${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]; then
  "\$tracker" start --quiet --token "\$token" --label "\${CODEX_AGENT_LABEL:-Codex Agent}" --kind codex --pid "\$\$" --cwd "\$PWD" --command "codex \$*" --codex-home "\${CODEX_HOME:-\$HOME/.codex}" || true
fi
# finish - report the raw Codex process exit status without masking it.
finish() { status=\$?; trap - EXIT; [ ! -x "\$tracker" ] || "\$tracker" finish --quiet --token "\$token" --status "\$status" || true; exit "\$status"; }
trap finish EXIT
"$raw_codex" "\$@"
EOF
  run_as_target chmod 0755 "$TARGET_HOME/.local/bin/codex"
}

# install_ornstein_model - configure ACC coding models through their owner.
# Interactive runs open the repeatable model screen with Ornstein as the
# startup default; automated runs add Ornstein without prompting.
install_ornstein_model() {
  msg "Configuring Agent Command Center models through linux_lmstudio_local_agents"
  if [ -t 0 ] && [ -t 1 ]; then
    LMLA_CONFIGURE_MODELS=1 run_lmstudio_local_agents_installer --select models
  else
    LMSTUDIO_ADD_MODELS=ornstein LMSTUDIO_MAIN_MODEL=ornstein \
      run_lmstudio_local_agents_installer --select models
  fi
}
