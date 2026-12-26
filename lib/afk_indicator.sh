#!/usr/bin/env bash
# Install the optional AFK indicator as a graphical-session user service.

ACC_AFK_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_hotkey_register >/dev/null 2>&1 || source "$ACC_AFK_LIB_DIR/acc_hotkeys.sh"
# shellcheck source=/dev/null
command -v acc_install_rust_tool >/dev/null 2>&1 || source "$ACC_AFK_LIB_DIR/acc_rust_tools.sh"
ACC_AFK_STATUS_KEY_PATH="$(acc_hotkey_key_path acc-afk-status)"

# Install the AFK program in the target user's bin directory.
# Parameters: none; uses TARGET_HOME and SCRIPT_DIR.
# Returns: the program installation status.
install_afk_indicator_program() {
  printf 'parameters=none\n' >&2
  local status=0
  local bin="$TARGET_HOME/.local/bin"
  acc_install_rust_tool acc-afk-windows "$bin/acc-afk-windows" || status=$?
  if [[ "$status" == 0 ]]; then
    run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/acc_afk_indicator.py" "$bin/acc-afk-indicator" &&
      run_as_target rm -f "$bin/afk_windows.py" || status=$?
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}
# Install AFK icons and enable the indicator service.
_configure_afk_indicator_icons_enable() {
  run_as_target tee "$unit" >/dev/null <<UNIT
[Unit]
Description=ACC AFK agent status indicator
After=graphical-session.target agent-command-center-tmux.service
PartOf=graphical-session.target

[Service]
Type=simple
StandardOutput=null
StandardError=journal
Environment="HOME=$TARGET_HOME"
Environment="PATH=$bin_dir:/usr/local/bin:/usr/bin:/bin"
ExecStart=$python_path $bin_dir/acc-afk-indicator --watch
Restart=on-failure
RestartSec=10

[Install]
WantedBy=graphical-session.target
UNIT
}
# Write the AFK hotkey binding helper scripts.
_configure_afk_indicator_bindings() {
  binding="$(run_as_target env "ACC_AFK_STATUS_HOTKEY=${ACC_AFK_STATUS_HOTKEY:-}" \
    "ACC_TRACKER_STATE_DIR=$state_dir" \
    "$bin_dir/acc-afk-hotkey" resolve 2>/dev/null || true)"
  if [ -z "$binding" ]; then
    # Last-resort fallback when the resolver cannot run; <Super>d is reserved
    # for the system hide-all-windows hotkey, so use the next closest letter.
    binding="<Super>f"
  fi
  run_as_target env "ACC_TRACKER_STATE_DIR=$state_dir" \
    "$bin_dir/acc-afk-hotkey" persist "$binding" >/dev/null 2>&1 || true
  acc_hotkey_register "$ACC_AFK_STATUS_KEY_PATH" 'ACC AFK Status' "$binding" \
    "/bin/bash ${bin_dir}/acc-afk-status" \
    || msg "Register the AFK status hotkey manually, or run acc-afk-status directly"

}
# Install the AFK indicator program and systemd unit.
_configure_afk_indicator_install_unit() {
  # Toggle the watcher’s prepared frame, with standalone fallback.
  run_as_target tee "$bin_dir/acc-afk-status" >/dev/null <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

# Send one request without importing Tk or probing virtual environments.
if python3 -S - <<'PYTHON' 2>/dev/null
import hashlib, os, socket
runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
identity = f"{runtime}\0{os.path.expanduser('~')}\0{os.environ.get('DISPLAY', ':0')}"
address = "\0acc-afk-toggle-" + hashlib.sha256(os.fsencode(identity)).hexdigest()
with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
    client.setblocking(False)
    client.sendto(b"toggle", address)
PYTHON
then
  exit 0
fi

# Ensure the GUI environment (PATH, DISPLAY, D-Bus) for the status window.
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
state_dir="${ACC_TRACKER_STATE_DIR:-$HOME/.local/state/codex-agent-tracker}"
mkdir -p "$state_dir"
pid_file="$state_dir/afk-show.pid"
if [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
  # A manual status window is already open; leave it until clicked away.
  exit 0
fi
printf '%s\n' "$$" > "$pid_file"
trap 'rm -f "$pid_file"' EXIT

# Pick an interpreter that can actually import tkinter: the system python3
# often lacks python3-tk, while the project venvs ship it (the systemd unit
# already runs through such a venv via its drop-in).
afk_python="$(command -v python3 || true)"
if [ -z "$afk_python" ] || ! "$afk_python" -c 'import tkinter' >/dev/null 2>&1; then
  afk_python=""
  for candidate in "$HOME"/projects/*/.venv/bin/python3; do
    if [ -x "$candidate" ] && "$candidate" -c 'import tkinter' >/dev/null 2>&1; then
      afk_python="$candidate"
      break
    fi
  done
fi
if [ -z "$afk_python" ]; then
  printf 'acc-afk-status: no python3 with tkinter found (install python3-tk)\n' >&2
  exit 1
fi
"$afk_python" "${HOME}/.local/bin/acc-afk-indicator" --show
EOF
  run_as_target chmod +x "$bin_dir/acc-afk-status"

  # Resolve the hotkey: ACC_AFK_STATUS_HOTKEY env override, then the persisted
  # afk_status_hotkey setting, then the closest free <Super><letter> scan.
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
  if ! command -v xinput >/dev/null 2>&1 || ! command -v xmodmap >/dev/null 2>&1 ||
      ! command -v xset >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y xinput x11-xserver-utils || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install xinput x11-xserver-utils'
      msg 'AFK media-key detection and display standby on X11 require xinput, xmodmap, and xset'
    fi
  fi
  if ! "$python_path" -c 'import ctypes; ctypes.CDLL("libwnck-3.so.0")' >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y libwnck-3-0 || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install libwnck-3-0'
      msg 'AFK window recovery requires the Wnck 3 runtime library'
    fi
  fi
  if ! command -v pactl >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get install -y pulseaudio-utils || { printf '1\n' >&2; return 1; }
    else
      note_sudo_required 'apt install pulseaudio-utils'
      msg 'The muted AFK timeout requires pactl to read the default output mute state'
    fi
  fi
  run_as_target mkdir -p "$unit_dir" || { printf '1\n' >&2; return 1; }
  install_afk_indicator_program || { printf '1\n' >&2; return 1; }
  acc_install_rust_tool acc-afk-hotkey "$bin_dir/acc-afk-hotkey" || { printf '1\n' >&2; return 1; }
  # The native program replaced this script.
  run_as_target rm -f "$bin_dir/acc_afk_hotkey.py"

  _configure_afk_indicator_install_unit
  local state_dir="$TARGET_HOME/.local/state/codex-agent-tracker"
  local binding
  _configure_afk_indicator_bindings
  local icon_dir="$TARGET_HOME/.local/share/acc-afk-icons"
  run_as_target mkdir -p "$icon_dir" || { printf '1\n' >&2; return 1; }
  run_as_target cp "$SCRIPT_DIR"/assets/afk-icons/*.png "$icon_dir/" || { printf '1\n' >&2; return 1; }
  _configure_afk_indicator_icons_enable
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
  local helper="$TARGET_HOME/.local/bin/acc-afk-windows"
  if ! detect_afk_indicator ||
      { [[ -x "$program" && -x "$helper" && ! -e "$TARGET_HOME/.local/bin/afk_windows.py" ]] &&
        cmp -s "$SCRIPT_DIR/scripts/acc_afk_indicator.py" "$program" &&
        acc_build_rust_tool acc-afk-windows &&
        cmp -s "$ACC_RUST_TOOLS_DIR/target/release/acc-afk-windows" "$helper"; }; then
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
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/acc-afk-indicator.service" \
    "$TARGET_HOME/.local/bin/acc-afk-indicator" \
    "$TARGET_HOME/.local/bin/acc-afk-windows" \
    "$TARGET_HOME/.local/bin/afk_windows.py" \
    "$TARGET_HOME/.local/state/codex-agent-tracker/afk-window-positions.json" \
    "$TARGET_HOME/.local/bin/acc-afk-status" \
    "$TARGET_HOME/.local/bin/acc-afk-hotkey" \
    "$TARGET_HOME/.local/bin/acc_afk_hotkey.py" || { printf '1\n' >&2; return 1; }
  run_as_target systemctl --user daemon-reload || { printf '1\n' >&2; return 1; }
  acc_hotkey_unregister "$ACC_AFK_STATUS_KEY_PATH"
  printf '0\n' >&2
  return 0
}
