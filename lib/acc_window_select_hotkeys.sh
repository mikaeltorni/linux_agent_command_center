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
#   - acc_install_window_select_hotkeys(bin_dir): wrapper + 20 number bindings
#     + the 4 arrow bindings.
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
#   $1: badge number (1..20) or "move-<direction>" for an arrow step.
acc_window_select_slot() {
  acc_hotkey_key_path "acc-window-select-$1"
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

  # Ctrl+Super+N is free in the desktop audit and shares the selector family.
  # Plain Super+N belongs to GNOME's active-notification focus.
  acc_hotkey_register "$(acc_window_select_slot "next-unviewed")" \
    "ACC Next Unviewed Finished Task" "<Control><Super>n" \
    "$bin_dir/acc-window-select --next-unviewed" || true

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
  run_as_target rm -f "$bin_dir/acc-window-select"
  if command -v gsettings >/dev/null 2>&1; then
    local app
    for app in 1 2 3 4 5 6 7 8 9; do
      run_as_target gsettings reset "$ACC_WINDOW_SELECT_GNOME_SCHEMA" \
        "${ACC_WINDOW_SELECT_GNOME_KEY_PREFIX}-${app}" 2>/dev/null || true
    done
  fi
}
