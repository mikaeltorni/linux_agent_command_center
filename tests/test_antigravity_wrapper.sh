#!/usr/bin/env bash
set -e
# Verify launch-local settings passed by the generated Antigravity wrapper.
set -euo pipefail
cd "$(dirname "$0")/.."
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
binary="$fixture/.local/share/linux_codex_claude_code_setup/antigravity/agy"
mkdir -p "$(dirname "$binary")"
write_stub() {
  cat > "$binary" <<STUB
#!/usr/bin/env bash
set -e
test "\$1" = --settings
jq -e '.agentMode == "accept-edits" and .toolPermission == "always-proceed" and .allowNonWorkspaceAccess == true and .showFeedbackSurvey == false and .statusLine.enabled' <<< "\$2"
test "\${AGY_CLI_HIDE_ACCOUNT_INFO:-}" = "$1"
shift 2
test "\$1" = -i && test "\$2" = 'check startup'
STUB
  chmod +x "$binary"
}
write_stub 1
awk "/<<'ANTIGRAVITY_WRAPPER'/ { copying=1; next } /^ANTIGRAVITY_WRAPPER$/ { exit } copying" lib/codex_agent_tracker.sh > "$fixture/wrapper"
env -u CODEX_AGENT_RUN_ID HOME="$fixture" AGENT_COMMAND_CENTER_SESSION_RUN=1 bash "$fixture/wrapper" -i 'check startup'
# An explicit opt-out value is preserved instead of forced back to 1.
write_stub 0
env -u CODEX_AGENT_RUN_ID HOME="$fixture" AGENT_COMMAND_CENTER_SESSION_RUN=1 AGY_CLI_HIDE_ACCOUNT_INFO=0 bash "$fixture/wrapper" -i 'check startup'
