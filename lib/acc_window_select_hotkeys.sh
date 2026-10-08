#!/usr/bin/env bash
# acc_window_select_hotkeys.sh — Install/uninstall the Ctrl+Super+<number>
# shortcuts that focus the numbered agent terminal of the current workspace,
# plus the wrapper they run.
#
# The outline helper paints 1..N on the terminals of each workspace; these
# bindings are the keyboard side of the same numbering: Ctrl+Super+1..0 focus
# terminals 1..10 and the Shift variants reach 11..20. GNOME ships
# Ctrl+Super+<number> as "open a new window of the dock app N", which would
# swallow the presses, so those defaults are disabled while ACC owns the keys
# and reset back to the GNOME default on uninstall.
#
# Ctrl+Super+<arrow> moves the selection through the same grid. That modifier
# was chosen by scanning the live session and the desktop repos for arrow
# bindings: plain Super+arrow is mutter tiling plus this machine's
# linux_monitor_window_hotkeys maximize/unmaximize row, Shift+Super+arrow is
# GNOME's move-to-monitor and move-to-workspace (linux_workspaces_setup relies
# on it), while Ctrl+Super+arrow is bound nowhere — and it keeps the whole
# selector on the one Ctrl+Super family the badges already use.
#
# Components:
#   - acc_install_window_select_hotkeys(bin_dir): selector wrappers, 20 number
#     bindings, 4 arrow bindings, Super+Above_Tab unread cycle, and Ctrl+Enter
#     review acknowledgement.
#   - acc_uninstall_window_select_hotkeys(bin_dir): drop both and restore GNOME.
#
# Sourced by lib/codex_agent_tracker.sh (install) and lib/lifecycle.sh
# (uninstall). Depends on lib/acc_hotkeys.sh and on run_as_target.

ACC_WINDOW_SELECT_HOTKEYS_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_hotkey_register >/dev/null 2>&1 \
  || source "$ACC_WINDOW_SELECT_HOTKEYS_LIB_DIR/acc_hotkeys.sh"

# Keyboard row in badge order: key `1` selects window 1 … key `0` selects
# window 10. The list is the single source of truth for both the plain and the
# Shift row, so the count only has to change here.
ACC_WINDOW_SELECT_KEYS=(1 2 3 4 5 6 7 8 9 0)
# Arrow steps in keyboard order, with the X11 keysym each one binds. The two
# lists are index-aligned and are the single source of truth for install and
# uninstall.
ACC_WINDOW_SELECT_DIRECTIONS=(left right up down)
ACC_WINDOW_SELECT_DIRECTION_KEYS=(Left Right Up Down)
# GNOME's own Ctrl+Super+<number> action, disabled while ACC owns the row.
ACC_WINDOW_SELECT_GNOME_SCHEMA="org.gnome.shell.keybindings"
ACC_WINDOW_SELECT_GNOME_KEY_PREFIX="open-new-window-application"

# acc_window_select_slot — dconf slot id for one selector binding.
#
# Args:
#   $1: badge number, "move-<direction>", "next-unviewed", or "skip-review".
acc_window_select_slot() {
  acc_hotkey_key_path "acc-window-select-$1"
}

# acc_window_select_group_binding — reserve/restore GNOME's overlapping chord.
#
# Args:
#   $1: "install" to remove Super+Above_Tab, "restore" to hand it back.
#   $2: target ~/.local/bin directory (for the corresponding state directory).
#
# Save the original array once; reinstalling cannot overwrite that backup.
# Alt and custom alternatives remain available. Restoration merges any user
# additions made while ACC owned the key, instead of resetting the whole key.
acc_window_select_group_binding() {
  local action="$1" bin_dir="$2"
  command -v gsettings >/dev/null 2>&1 || return 1
  local state_dir="${AGENT_COMMAND_CENTER_STATE_DIR:-${CODEX_AGENT_TRACKER_STATE_DIR:-${bin_dir%/bin}/state/codex-agent-tracker}}"
  local backup="$state_dir/window-select-switch-group.txt"
  local schema="org.gnome.desktop.wm.keybindings" key="switch-group"
  local current original replacement
  current="$(run_as_target gsettings get "$schema" "$key")" || return 1
  original="$current"
  if [[ "$action" == restore ]]; then
    run_as_target test -f "$backup" || return 0
    original="$(run_as_target cat "$backup")" || return 1
  fi
  replacement="$(run_as_target python3 - "$action" "$current" "$original" <<'PYCODE'
import ast
import sys

def array(value):
    result = ast.literal_eval(value.removeprefix('@as '))
    if not isinstance(result, list) or not all(isinstance(item, str) for item in result):
        raise ValueError('invalid GNOME switch-group array')
    return result

# Above_Tab is Mutter's layout-independent physical key; named variants can
# refer to the same key on Nordic/US layouts. Modified Shift/Alt chords stay.
reserved = {'<super>above_tab', '<super>section', '<super>grave', '<super>0x31'}
action, raw_current, raw_original = sys.argv[1:]
current, original = array(raw_current), array(raw_original)
filtered = [item for item in original if item.lower() not in reserved]
if action == 'install':
    result = [item for item in current if item.lower() not in reserved]
elif current == filtered:
    result = original
else:
    result = current + [item for item in original
                        if item.lower() in reserved and item not in current]
print(repr(result))
PYCODE
)" || { msg "Could not reserve/restore Super+Above_Tab; leaving GNOME settings intact"; return 1; }
  if [[ "$current" != "$replacement" && ! ( "$current" == '@as []' && "$replacement" == '[]' ) ]]; then
    if [[ "$action" == install ]] && ! run_as_target test -f "$backup"; then
      run_as_target mkdir -p "$state_dir" || return 1
      printf '%s\n' "$current" | run_as_target tee "$backup" >/dev/null || return 1
    fi
    run_as_target gsettings set "$schema" "$key" "$replacement" || return 1
    msg "Updated GNOME switch-group alternatives for Super+Above_Tab ($action)"
  fi
  if [[ "$action" == restore ]]; then
    run_as_target rm -f "$backup"
  fi
}

# acc_install_window_select_hotkeys — install the wrapper, the 20 number
# bindings, and the 4 arrow bindings.
#
# Args:
#   $1: target ~/.local/bin directory.
acc_install_window_select_hotkeys() {
  local bin_dir="$1"
  run_as_target tee "$bin_dir/acc-window-select" >/dev/null <<'EOF'
#!/usr/bin/env bash
# acc-window-select — hotkey entry point for the numbered agent terminals.
# Focuses the terminal whose top-left badge shows the pressed number on the
# current workspace. Started from a GNOME shortcut, so it establishes the GUI
# environment its xdotool calls need.
set -euo pipefail

export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export DISPLAY="${DISPLAY:-:0}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "${XDG_RUNTIME_DIR}/bus" ]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
fi
if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.config/codex-agent-tracker/env"
fi
exec python3 "${HOME}/.local/bin/acc_window_select.py" "$@"
EOF
  run_as_target chmod +x "$bin_dir/acc-window-select"

  run_as_target tee "$bin_dir/acc-skip-review" >/dev/null <<'EOF'
#!/usr/bin/env bash
# acc-skip-review — acknowledge the next unread task without opening it.
set -euo pipefail

export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export DISPLAY="${DISPLAY:-:0}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "${XDG_RUNTIME_DIR}/bus" ]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
fi
if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.config/codex-agent-tracker/env"
fi
exec python3 "${HOME}/.local/bin/acc_skip_review.py" "$@"
EOF
  run_as_target chmod +x "$bin_dir/acc-skip-review"

  local position key number
  for position in "${!ACC_WINDOW_SELECT_KEYS[@]}"; do
    key="${ACC_WINDOW_SELECT_KEYS[$position]}"
    number=$((position + 1))
    acc_hotkey_register "$(acc_window_select_slot "$number")" \
      "ACC Focus Agent Terminal $number" "<Control><Super>${key}" \
      "$bin_dir/acc-window-select $number" || true
    acc_hotkey_register "$(acc_window_select_slot "$((number + 10))")" \
      "ACC Focus Agent Terminal $((number + 10))" \
      "<Shift><Control><Super>${key}" \
      "$bin_dir/acc-window-select $((number + 10))" || true
  done

  local index direction arrow
  for index in "${!ACC_WINDOW_SELECT_DIRECTIONS[@]}"; do
    direction="${ACC_WINDOW_SELECT_DIRECTIONS[$index]}"
    arrow="${ACC_WINDOW_SELECT_DIRECTION_KEYS[$index]}"
    acc_hotkey_register "$(acc_window_select_slot "move-$direction")" \
      "ACC Move Agent Terminal Selection $direction" \
      "<Control><Super>${arrow}" \
      "$bin_dir/acc-window-select --move $direction" || true
  done

  # Mutter resolves Above_Tab to the physical key above Tab on every layout.
  # Phrase Automation forwards the same key while Super is held.
  if acc_window_select_group_binding install "$bin_dir"; then
    acc_hotkey_register "$(acc_window_select_slot "next-unviewed")" \
      "ACC Next Unviewed Finished Task" "<Super>Above_Tab" \
      "$bin_dir/acc-window-select --next-unviewed" || true
  fi
  acc_hotkey_register "$(acc_window_select_slot "skip-review")" \
    "ACC Skip Next Task Review" "<Control>Return" \
    "$bin_dir/acc-skip-review" || true

  # Free the row from GNOME's dash "open new window of application N".
  if command -v gsettings >/dev/null 2>&1; then
    local app
    for app in 1 2 3 4 5 6 7 8 9; do
      run_as_target gsettings set "$ACC_WINDOW_SELECT_GNOME_SCHEMA" \
        "${ACC_WINDOW_SELECT_GNOME_KEY_PREFIX}-${app}" "@as []" 2>/dev/null || true
    done
    msg "Disabled GNOME Ctrl+Super+<number> app shortcuts for the ACC terminals"
  fi
}

# acc_uninstall_window_select_hotkeys — drop the bindings and the wrapper, and
# hand Ctrl+Super+<number> back to GNOME.
#
# Args:
#   $1: target ~/.local/bin directory.
acc_uninstall_window_select_hotkeys() {
  local bin_dir="$1"
  local number direction
  for number in $(seq 1 $(( ${#ACC_WINDOW_SELECT_KEYS[@]} * 2 ))); do
    acc_hotkey_unregister "$(acc_window_select_slot "$number")"
  done
  for direction in "${ACC_WINDOW_SELECT_DIRECTIONS[@]}"; do
    acc_hotkey_unregister "$(acc_window_select_slot "move-$direction")"
  done
  acc_hotkey_unregister "$(acc_window_select_slot "next-unviewed")"
  acc_hotkey_unregister "$(acc_window_select_slot "skip-review")"
  acc_window_select_group_binding restore "$bin_dir" || true
  run_as_target rm -f "$bin_dir/acc-window-select" "$bin_dir/acc-skip-review"
  if command -v gsettings >/dev/null 2>&1; then
    local app
    for app in 1 2 3 4 5 6 7 8 9; do
      run_as_target gsettings reset "$ACC_WINDOW_SELECT_GNOME_SCHEMA" \
        "${ACC_WINDOW_SELECT_GNOME_KEY_PREFIX}-${app}" 2>/dev/null || true
    done
  fi
}
