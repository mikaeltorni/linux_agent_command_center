#!/usr/bin/env bash
# Verify installer coordination against synthetic status-bar checkouts.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sandbox="$(mktemp -d)"
trap 'rm -rf -- "$sandbox"' EXIT
export TARGET_HOME="$sandbox/home" TARGET_USER=test SCRIPT_DIR="$sandbox/stack/acc"
unset CLAUDE_CODE_STATUS_BAR_DIR
mkdir -p "$SCRIPT_DIR"
for owner in linux_coding_agents_status_bar claude_code_status_bar; do
  checkout="$TARGET_HOME/projects/$owner"
  mkdir -p "$checkout"
  printf 'print("%s")\n' "$owner" > "$checkout/agent_field_selection.py"
done
source "$root/lib/status_bar_coordination.sh"
[[ "$(_acc_status_bar_selection_toml codex)" == linux_coding_agents_status_bar ]]
rm -rf -- "$TARGET_HOME/projects/linux_coding_agents_status_bar"
[[ "$(_acc_status_bar_selection_toml codex)" == claude_code_status_bar ]]
printf '%s\n' 'PASS: canonical status-bar checkout and former directory fallback'
