#!/usr/bin/env bash
# Verify the Kitty help component is idempotent and preserves user configuration.
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export TARGET_HOME="$tmp"
run_as_target() { "$@"; }
source "$root/lib/kitty_command_help.sh"
mkdir -p "$tmp/.config/kitty"
printf '# personal\nfont_size 12\n' > "$tmp/.config/kitty/kitty.conf"
install_kitty_command_help
install_kitty_command_help
grep -q '^font_size 12$' "$tmp/.config/kitty/kitty.conf"
[[ "$(grep -c '^include acc-command-help.conf$' "$tmp/.config/kitty/kitty.conf")" == 1 ]]
grep -q '^map ctrl+f1 launch --type=background' "$tmp/.config/kitty/acc-command-help.conf"
grep -q 'zenity --text-info' "$tmp/.config/kitty/acc-command-help.conf"
! grep -q 'less -R' "$tmp/.config/kitty/acc-command-help.conf"
grep -q 'help overview' "$tmp/.config/kitty/acc-command-help.conf"
grep -q 'agent-command-center' "$tmp/.config/kitty/acc-command-help.conf"
detect_kitty_command_help
uninstall_kitty_command_help
grep -q '^font_size 12$' "$tmp/.config/kitty/kitty.conf"
! grep -q '^include acc-command-help.conf$' "$tmp/.config/kitty/kitty.conf"
[[ ! -e "$tmp/.config/kitty/acc-command-help.conf" ]]
printf 'Kitty help installer checks passed\n'
