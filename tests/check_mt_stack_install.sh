#!/usr/bin/env bash
# Run ACC through a real mt_stack checkout with isolated dependency fixtures.
# Usage: bash tests/check_mt_stack_install.sh MT_STACK PROGRAMMING_PROMPTS
set -euo pipefail

if (( $# != 2 || EUID == 0 )); then
  printf 'Usage as a non-root user: %s MT_STACK PROGRAMMING_PROMPTS\n' "$0" >&2
  exit 2
fi
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
hub="$(realpath "$1")"
prompts="$(realpath "$2")"
test -f "$hub/install.sh"
test -f "$prompts/scripts/global_instructions.py"

sandbox="$(mktemp -d)"
trap 'rm -rf -- "$sandbox"' EXIT
projects="$sandbox/workstation projects"
fixture_home="$sandbox/empty home"
fixture_bin="$sandbox/test-bin"
calls="$sandbox/delegation.log"
acc="$projects/agent_command_center"
cli="$projects/linux_codex_claude_code_setup"
outline="$projects/linux_window_selection_indicator"
mkdir -p "$fixture_home" "$fixture_bin" "$acc" "$cli" "$outline" "$projects/programming_prompts"
cp -R "$root"/{.installer-support,assets,configs,installer,lib,scripts,install.sh} "$acc/"
if [[ -e "$prompts/.git" ]]; then
  git -C "$prompts" archive HEAD | tar -xf - -C "$projects/programming_prompts"
else
  cp -R "$prompts/." "$projects/programming_prompts/"
fi
for owner in "$acc" "$cli" "$outline" "$projects/programming_prompts"; do
  git init -q "$owner"
  git -C "$owner" remote add origin "https://github.com/mikaeltorni/${owner##*/}.git"
done

cat > "$fixture_bin/getent" <<'SH'
#!/bin/sh
if [ "$1" = passwd ] && [ "$2" = "$USER" ]; then
  printf '%s:x:%s:%s::%s:/bin/bash\n' "$USER" "$(id -u)" "$(id -g)" "$HOME"
else
  exec /usr/bin/getent "$@"
fi
SH
cat > "$fixture_bin/blocked-effect" <<'SH'
#!/bin/sh
printf 'unexpected effect: %s %s\n' "${0##*/}" "$*" >> "$ACC_TEST_CALLS"
exit 97
SH
cat > "$fixture_bin/node" <<'SH'
#!/bin/sh
[ "$#" -eq 1 ] && [ "$1" = --version ] || exit 96
printf 'v22.23.5\n'
SH
cat > "$fixture_bin/npm" <<'SH'
#!/bin/sh
[ "$#" -eq 1 ] && [ "$1" = --version ] || exit 96
printf '10.9.9\n'
SH
chmod +x "$fixture_bin/getent" "$fixture_bin/blocked-effect" "$fixture_bin/node" "$fixture_bin/npm"
for name in apt apt-get sudo systemctl gsettings gnome-extensions curl wget; do
  ln -s blocked-effect "$fixture_bin/$name"
done

cat > "$cli/install.sh" <<'SH'
#!/bin/sh
case "$*" in
  --list-components)
    printf 'codex_cli\tCodex CLI\ton\tAgent tools\nlocal_model\tLocal model\ton\tModels\n' ;;
  '--select codex_cli') printf 'CLI: %s\n' "$*" >> "$ACC_TEST_CALLS" ;;
  *) exit 92 ;;
esac
SH
cat > "$outline/install.sh" <<'SH'
#!/bin/sh
case "$*" in
  --detect)
    status=absent
    [ ! -f "$HOME/.test-focus-outline" ] || status=installed
    printf 'outline\t%s\nptr\tabsent\n' "$status" ;;
  '--select outline')
    printf 'Focus: %s\n' "$*" >> "$ACC_TEST_CALLS"
    touch "$HOME/.test-focus-outline" ;;
  *)
    printf 'unexpected focus request: %s\n' "$*" >> "$ACC_TEST_CALLS"
    exit 93 ;;
esac
SH

test_env=(env -i "HOME=$fixture_home" "XDG_RUNTIME_DIR=$fixture_home/run" "DBUS_SESSION_BUS_ADDRESS=unix:path=/dev/null" "USER=$(id -un)" "PATH=$fixture_bin:/usr/bin:/bin"
  "XDG_STATE_HOME=$fixture_home/.local/state" "ACC_TEST_CALLS=$calls" "GIT_CONFIG_GLOBAL=/dev/null"
  GIT_TERMINAL_PROMPT=0 LANG=C.UTF-8)
installer=(bash "$hub/install.sh" --workstation --offline --projects-dir "$projects")
selection=(--components agent_command_center=claude_integration)

if ! "${test_env[@]}" "${installer[@]}" --select agent_command_center "${selection[@]}" --dry-run > "$sandbox/preview.log" 2>&1; then
  tail -n 40 "$sandbox/preview.log" >&2
  exit 1
fi
test ! -e "$calls"
test ! -e "$fixture_home/.local/bin/agent-command-center"
for action in --select --reconfigure; do
  if ! "${test_env[@]}" "${installer[@]}" "$action" agent_command_center "${selection[@]}" > "$sandbox/apply.log" 2>&1; then
    tail -n 40 "$sandbox/apply.log" >&2
    [[ ! -f "$calls" ]] || cat "$calls" >&2
    exit 1
  fi
done
printf 'Focus: --select outline\nCLI: --select codex_cli\nCLI: --select codex_cli\n' | diff -u - "$calls"
test -f "$fixture_home/.claude/load-project-agents"
test -f "$fixture_home/.local/bin/global_instructions.py"
dispatcher="$fixture_home/.local/bin/agent-command-center"
"${test_env[@]}" "$dispatcher" help cla > "$sandbox/help.log" 2>&1
grep -q 'Cline' "$sandbox/help.log"
"${test_env[@]}" "$dispatcher" sessions list > "$sandbox/sessions.log" 2>&1
grep -q '^No agent sessions recorded yet\.$' "$sandbox/sessions.log"
printf 'PASS: mt_stack installs and reconfigures ACC from a custom checkout parent and reuses the focus outline\n'
