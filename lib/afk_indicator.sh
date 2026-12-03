#!/usr/bin/env bash
# Install the optional AFK indicator as a graphical-session user service.

# Install the AFK program in the target user's bin directory.
# Parameters: none; uses TARGET_HOME and SCRIPT_DIR.
# Returns: the program installation status.
install_afk_indicator_program() {
  printf 'parameters=none\n' >&2
  local status=0
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/acc_afk_indicator.py" \
    "$TARGET_HOME/.local/bin/acc-afk-indicator" || status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# configure_afk_indicator — install and enable the indicator.
# Parameters: none; uses TARGET_HOME and SCRIPT_DIR.
# Returns: 0 on success, 1 on installation failure.
configure_afk_indicator() {
  printf 'parameters=none\n' >&2
  local bin_dir="$TARGET_HOME/.local/bin"
  local unit_dir="$TARGET_HOME/.config/systemd/user"
  local unit="$unit_dir/acc-afk-indicator.service"
  local python_path
  python_path="$(command -v python3)"
  if ! "$python_path" -c 'import tkinter' >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y python3-tk || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install python3-tk'
      msg 'AFK indicator requires python3-tk before it can start'
    fi
  fi
  if ! "$python_path" -c 'import ctypes; [ctypes.CDLL(name) for name in ("libcairo.so.2", "libpango-1.0.so.0", "libpangocairo-1.0.so.0", "libgobject-2.0.so.0")]' >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libglib2.0-0 || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libglib2.0-0'
      msg 'AFK indicator requires Cairo and Pango libraries for smooth text'
    fi
  fi
  if ! command -v xinput >/dev/null 2>&1 || ! command -v xmodmap >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y xinput x11-xserver-utils || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install xinput x11-xserver-utils'
      msg 'AFK media-key detection on X11 requires xinput and xmodmap'
    fi
  fi
  run_as_target mkdir -p "$unit_dir" || { printf '1\n' >&2; return 1; }
  install_afk_indicator_program || { printf '1\n' >&2; return 1; }
  local icon_dir="$TARGET_HOME/.local/share/acc-afk-icons"
  run_as_target mkdir -p "$icon_dir" || { printf '1\n' >&2; return 1; }
  run_as_target cp "$SCRIPT_DIR"/assets/afk-icons/*.png "$icon_dir/" || { printf '1\n' >&2; return 1; }
  run_as_target tee "$unit" >/dev/null <<UNIT
[Unit]
Description=ACC AFK agent status indicator
After=graphical-session.target agent-command-center-tmux.service
PartOf=graphical-session.target

[Service]
Type=simple
Environment="HOME=$TARGET_HOME"
Environment="PATH=$bin_dir:/usr/local/bin:/usr/bin:/bin"
ExecStart=$python_path $bin_dir/acc-afk-indicator --watch
Restart=on-failure
RestartSec=10

[Install]
WantedBy=graphical-session.target
UNIT
  run_as_target systemctl --user daemon-reload || { printf '1\n' >&2; return 1; }
  run_as_target systemctl --user enable acc-afk-indicator.service || { printf '1\n' >&2; return 1; }
  if "$python_path" -c 'import tkinter, ctypes; [ctypes.CDLL(name) for name in ("libcairo.so.2", "libpango-1.0.so.0", "libpangocairo-1.0.so.0", "libgobject-2.0.so.0")]' >/dev/null 2>&1; then
    run_as_target systemctl --user restart acc-afk-indicator.service || { printf '1\n' >&2; return 1; }
  fi
  printf '0\n' >&2
  return 0
}

# detect_afk_indicator — check for the user unit.
# Parameters: none; uses TARGET_HOME.
# Returns: 0 when installed, 1 otherwise.
detect_afk_indicator() {
  printf 'parameters=none\n' >&2
  if [ -f "$TARGET_HOME/.config/systemd/user/acc-afk-indicator.service" ]; then
    printf '0\n' >&2
    return 0
  fi
  printf '1\n' >&2
  return 1
}

# Refresh a stale AFK program without reconfiguring its service.
# Parameters: none; uses TARGET_HOME, SCRIPT_DIR and ACC_SKIP_SERVICE_START.
# Returns: zero if current, absent, or refreshed; otherwise the failure status.
refresh_installed_afk_indicator() {
  printf 'parameters=none\n' >&2
  local program="$TARGET_HOME/.local/bin/acc-afk-indicator"
  if ! detect_afk_indicator ||
      { [[ -x "$program" ]] && cmp -s "$SCRIPT_DIR/scripts/acc_afk_indicator.py" "$program"; }; then
    printf '0\n' >&2
    return 0
  fi

  local status=0
  install_afk_indicator_program || status=$?
  # Login refresh runs before the tracker, which the AFK service waits for.
  if [[ "$status" == "0" && "${ACC_SKIP_SERVICE_START:-0}" != "1" ]]; then
    msg "Applying AFK display update with systemctl --user try-restart acc-afk-indicator.service"
    run_as_target systemctl --user try-restart acc-afk-indicator.service || status=$?
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# uninstall_afk_indicator — remove the optional service and program.
# Parameters: none; uses TARGET_HOME.
# Returns: 0 on success, 1 on failure.
uninstall_afk_indicator() {
  printf 'parameters=none\n' >&2
  run_as_target systemctl --user disable --now acc-afk-indicator.service >/dev/null 2>&1 || true
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/acc-afk-indicator.service" "$TARGET_HOME/.local/bin/acc-afk-indicator" || { printf '1\n' >&2; return 1; }
  run_as_target systemctl --user daemon-reload || { printf '1\n' >&2; return 1; }
  printf '0\n' >&2
  return 0
}
