#!/usr/bin/env bash
# Install the ACC reference shortcut without replacing personal Kitty settings.

# Parameters: none. Returns: installation status.
install_kitty_command_help() {
  printf 'parameters=none\n' >&2
  local dir="$TARGET_HOME/.config/kitty"
  run_as_target mkdir -p "$dir"
  run_as_target touch "$dir/kitty.conf"
  if ! grep -Fxq 'include acc-command-help.conf' "$dir/kitty.conf"; then
    printf '\ninclude acc-command-help.conf\n' | run_as_target tee -a "$dir/kitty.conf" >/dev/null
  fi
  printf '%s\n' 'map ctrl+f1 launch --type=background sh -c "exec /usr/bin/python3 \"$HOME/.local/bin/acc-help-overlay\" 2>/dev/null"' 'map alt+f1 launch --type=background sh -c "exec /usr/bin/python3 \"$HOME/.local/bin/acc-help-overlay\" --active 2>/dev/null"' | run_as_target tee "$dir/acc-command-help.conf" >/dev/null
  # GNOME's stock overview shortcut grabs Alt+F1 before Kitty sees it.
  # Keep a receipt so uninstall restores that binding only if still vacant.
  if [[ "$(run_as_target gsettings get org.gnome.desktop.wm.keybindings panel-main-menu 2>/dev/null || true)" == "['<Alt>F1']" ]]; then
    if run_as_target gsettings set org.gnome.desktop.wm.keybindings panel-main-menu '[]'; then
      run_as_target touch "$dir/.acc-alt-f1-overview"
    fi
  fi
  printf '0\n' >&2
}

# Parameters: none. Returns: success when the binding is installed.
detect_kitty_command_help() {
  printf 'parameters=none\n' >&2
  if grep -Fxq 'include acc-command-help.conf' "$TARGET_HOME/.config/kitty/kitty.conf" 2>/dev/null && grep -q '^map ctrl+f1 launch --type=background sh -c .*acc-help-overlay' "$TARGET_HOME/.config/kitty/acc-command-help.conf" 2>/dev/null; then
    printf '0\n' >&2
    return 0
  fi
  printf '1\n' >&2
  return 1
}

# Parameters: none. Returns: removal status.
uninstall_kitty_command_help() {
  printf 'parameters=none\n' >&2
  local conf="$TARGET_HOME/.config/kitty/kitty.conf"
  if [ -f "$conf" ]; then
    run_as_target sed -i '/^include acc-command-help\.conf$/d' "$conf"
  fi
  run_as_target rm -f "$TARGET_HOME/.config/kitty/acc-command-help.conf"
  local receipt="$TARGET_HOME/.config/kitty/.acc-alt-f1-overview"
  if [[ -f "$receipt" ]]; then
    if [[ "$(run_as_target gsettings get org.gnome.desktop.wm.keybindings panel-main-menu 2>/dev/null || true)" == '@as []' ]]; then
      run_as_target gsettings set org.gnome.desktop.wm.keybindings panel-main-menu "['<Alt>F1']" || return 1
    fi
    run_as_target rm -f "$receipt"
  fi
  printf '0\n' >&2
}
