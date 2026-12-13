#!/usr/bin/env bash
# acc_rate_limit_hotkeys.sh — Install/uninstall the two GNOME shortcuts (and the
# wrapper they run) for hiding and restoring rate-limited agent terminals.
# Sourced by lib/codex_agent_tracker.sh (install) and lib/lifecycle.sh
# (uninstall). Depends on lib/acc_hotkeys.sh and on run_as_target.

ACC_RATE_LIMIT_HOTKEYS_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_hotkey_register >/dev/null 2>&1 \
  || source "$ACC_RATE_LIMIT_HOTKEYS_LIB_DIR/acc_hotkeys.sh"

# Rate-limited window hotkeys. The Nordic key left of 1 (`section`) hides
# blocked terminals. The key left of Backspace (`dead_acute` / Shift `dead_grave`)
# requires `<Super>` so GNOME Shell / Mutter on X11 does not passively grab
# Shift+<AE12> with NumLock/CapsLock active and block backticks (` / ```).
ACC_RATE_LIMIT_HIDE_KEY_PATH="$(acc_hotkey_key_path acc-rate-limit-hide)"
ACC_RATE_LIMIT_SHOW_KEY_PATH="$(acc_hotkey_key_path acc-rate-limit-show)"
ACC_RATE_LIMIT_HIDE_BINDING="section"
ACC_RATE_LIMIT_SHOW_BINDING="<Super>dead_acute"

# acc_install_rate_limit_window_hotkeys — install the wrapper the two shortcuts
# run and register both bindings.
# Parameters: $1 - target ~/.local/bin directory.
# Returns: 0 on completion.
acc_install_rate_limit_window_hotkeys() {
  printf 'bin_dir=%s\n' "$1" >&2
  local bin_dir="$1"
  run_as_target tee "$bin_dir/acc-rate-limit-windows" >/dev/null <<'EOF'
#!/usr/bin/env bash
# acc-rate-limit-windows — hotkey entry point for the rate-limited terminals.
# Hides blocked agent windows, or restores and tiles them once the limit is
# over. Started from a GNOME shortcut, so it establishes the GUI environment
# its xdotool and D-Bus calls need.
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
exec python3 "${HOME}/.local/bin/acc_rate_limit_windows.py" "$@"
EOF
  run_as_target chmod +x "$bin_dir/acc-rate-limit-windows"
  acc_hotkey_register "$ACC_RATE_LIMIT_HIDE_KEY_PATH" \
    'ACC Hide Rate-Limited Windows' "$ACC_RATE_LIMIT_HIDE_BINDING" \
    "$bin_dir/acc-rate-limit-windows hide" || true
  acc_hotkey_register "$ACC_RATE_LIMIT_SHOW_KEY_PATH" \
    'ACC Restore Rate-Limited Windows' "$ACC_RATE_LIMIT_SHOW_BINDING" \
    "$bin_dir/acc-rate-limit-windows show" || true
  printf '0\n' >&2
}

# acc_uninstall_rate_limit_window_hotkeys — drop both shortcuts and the wrapper.
# Parameters: $1 - target ~/.local/bin directory.
# Returns: 0 on completion.
acc_uninstall_rate_limit_window_hotkeys() {
  printf 'bin_dir=%s\n' "$1" >&2
  local bin_dir="$1"
  acc_hotkey_unregister "$ACC_RATE_LIMIT_HIDE_KEY_PATH"
  acc_hotkey_unregister "$ACC_RATE_LIMIT_SHOW_KEY_PATH"
  run_as_target rm -f "$bin_dir/acc-rate-limit-windows"
  printf '0\n' >&2
}

