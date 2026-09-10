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
# Components:
#   - acc_install_window_select_hotkeys(bin_dir): wrapper + 20 bindings.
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
# GNOME's own Ctrl+Super+<number> action, disabled while ACC owns the row.
ACC_WINDOW_SELECT_GNOME_SCHEMA="org.gnome.shell.keybindings"
ACC_WINDOW_SELECT_GNOME_KEY_PREFIX="open-new-window-application"

# acc_window_select_slot — dconf slot id for one badge number.
#
# Args:
#   $1: badge number (1..20).
acc_window_select_slot() {
  acc_hotkey_key_path "acc-window-select-$1"
}

# acc_install_window_select_hotkeys — install the wrapper and all 20 bindings.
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
  local number
  for number in $(seq 1 $(( ${#ACC_WINDOW_SELECT_KEYS[@]} * 2 ))); do
    acc_hotkey_unregister "$(acc_window_select_slot "$number")"
  done
  run_as_target rm -f "$bin_dir/acc-window-select"
  if command -v gsettings >/dev/null 2>&1; then
    local app
    for app in 1 2 3 4 5 6 7 8 9; do
      run_as_target gsettings reset "$ACC_WINDOW_SELECT_GNOME_SCHEMA" \
        "${ACC_WINDOW_SELECT_GNOME_KEY_PREFIX}-${app}" 2>/dev/null || true
    done
  fi
}
