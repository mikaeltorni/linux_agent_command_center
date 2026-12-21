#!/usr/bin/env bash
# agent_sessions.sh — Agent tmux session list, Super+S hotkey, and env toggle.
#
# Components:
#   - configure_agent_sessions(): Enable session wrapping and register Super+S.
#   - detect_agent_sessions(): Report whether the feature is installed.
#   - uninstall_agent_sessions(): Remove the hotkey binding and env toggle.
#
# Depends on configure_codex_agent_tracker() running first (component dependency).

ACC_SESSIONS_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
command -v acc_hotkey_register >/dev/null 2>&1 || source "$ACC_SESSIONS_LIB_DIR/acc_hotkeys.sh"
ACC_SESSIONS_KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/"
# Kept as the schema name earlier revisions and tests reference.
ACC_SESSIONS_GSETTINGS_SCHEMA="$ACC_HOTKEYS_GSETTINGS_SCHEMA"
# Install the agent-session helper scripts and entrypoints.
_configure_agent_sessions_install_scripts() {
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi

  run_as_target mkdir -p "$bin_dir" "$config_dir"
  run_as_target install -D -m 0644 "$scripts_source/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0644 "$scripts_source/kitty_session_title.py" "$bin_dir/kitty_session_title.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_workspace_placement.py" "$bin_dir/acc_workspace_placement.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_session_monitors.py" "$bin_dir/acc_session_monitors.py"

  run_as_target tee "$bin_dir/acc-agent-sessions" >/dev/null <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

# Ensure the GUI environment (PATH, DISPLAY, D-Bus) for spawned session processes.
acc_sessions_ensure_gui_env() {
  export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
  export DISPLAY="${DISPLAY:-:0}"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "${XDG_RUNTIME_DIR}/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
  fi
}

acc_sessions_ensure_gui_env
if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.config/codex-agent-tracker/env"
fi
exec "${HOME}/.local/bin/agent-command-center" sessions browse
EOF
  run_as_target chmod +x "$bin_dir/acc-agent-sessions"

  run_as_target tee "$bin_dir/acc-session-worktrees" >/dev/null <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

# Ensure the GUI environment (PATH, DISPLAY, D-Bus) for the zenity overlay.
acc_sessions_ensure_gui_env() {
  export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
  export DISPLAY="${DISPLAY:-:0}"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "${XDG_RUNTIME_DIR}/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
  fi
}

acc_sessions_ensure_gui_env
if [ -f "$HOME/.config/codex-agent-tracker/env" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.config/codex-agent-tracker/env"
fi
exec "${HOME}/.local/bin/agent-command-center" sessions worktrees --gui "$@"
EOF
  run_as_target chmod +x "$bin_dir/acc-session-worktrees"

}
# Install the agent-session systemd units and enable them.
_configure_agent_sessions_install_services() {
  run_as_target mkdir -p "$systemd_dir"

  # Notify when the session-toggle variables already exist elsewhere in the
  # user's system before this writes them into the tracker env file.
  if declare -F acc_env_var_notice >/dev/null 2>&1; then
    acc_env_var_notice ACC_SESSIONS
    acc_env_var_notice ACC_SESSIONS_RESTORE_ON_BOOT
  else
    local _sessions_var
    for _sessions_var in ACC_SESSIONS ACC_SESSIONS_RESTORE_ON_BOOT; do
      if [ -n "${!_sessions_var+x}" ]; then
        msg "Notice: $_sessions_var already exists in current environment ($_sessions_var=${!_sessions_var}) - the installer will keep it"
      fi
    done
  fi

  if [ -f "$env_file" ]; then
    if ! run_as_target grep -q '^export ACC_SESSIONS=' "$env_file" 2>/dev/null; then
      run_as_target tee -a "$env_file" >/dev/null <<'EOF'
export ACC_SESSIONS=1
EOF
    else
      run_as_target sed -i 's/^export ACC_SESSIONS=.*/export ACC_SESSIONS=1/' "$env_file"
    fi
    if ! run_as_target grep -q '^export ACC_SESSIONS_RESTORE_ON_BOOT=' "$env_file" 2>/dev/null; then
      run_as_target tee -a "$env_file" >/dev/null <<'EOF'
export ACC_SESSIONS_RESTORE_ON_BOOT=0
EOF
    fi
  else
    run_as_target tee "$env_file" >/dev/null <<'EOF'
export ACC_SESSIONS=1
export ACC_SESSIONS_RESTORE_ON_BOOT=0
EOF
  fi
  # Keep the env file owner-only (0600) after any tee/sed write to it.
  run_as_target chmod 600 "$env_file" 2>/dev/null || true

  run_as_target tee "$restore_service" >/dev/null <<EOF
[Unit]
Description=Restore ACC sessions selected for graphical login
After=graphical-session.target ${harness_refresh_service}

[Service]
Type=oneshot
Environment=HOME=${TARGET_HOME}
ExecStart=/bin/bash -lc 'if [ -f "${config_dir}/env" ]; then . "${config_dir}/env"; fi; exec "${bin_dir}/agent-command-center" sessions restore'
RemainAfterExit=yes

[Install]
WantedBy=graphical-session.target
EOF
  reload_systemd_daemon
  # During login this function is running inside the refresh service. A
  # synchronous start would wait for that same service to finish.
  if [[ "${ACC_HARNESS_REFRESH_ONLY:-0}" != 1 ]]; then
    enable_systemd_service "acc-agent-sessions-restore.service"
  fi

  acc_hotkey_register "$ACC_SESSIONS_KEY_PATH" 'ACC Agent Sessions' '<Super>s' \
    "/bin/bash ${bin_dir}/acc-agent-sessions" \
    || msg "Register Super+S manually, or run acc-agent-sessions directly"
  printf '0\n'
}





# Enable wrapped launches and register Super+S.
# Parameters: none. Returns: successful session configuration status.
configure_agent_sessions() {
  printf 'parameters=none\n'
  msg "Configuring agent tmux sessions and Super+S session list"

  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local env_file="$config_dir/env"
  local scripts_source="${ACC_DIR:-$SCRIPT_DIR}/scripts"
  _configure_agent_sessions_install_scripts
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local restore_service="$systemd_dir/acc-agent-sessions-restore.service"
  local harness_refresh_service="${ACC_HARNESS_REFRESH_SERVICE_NAME:-acc-harness-refresh.service}"
  _configure_agent_sessions_install_services
}

# detect_agent_sessions — true when session wrapping and the list helper exist.
detect_agent_sessions() {
  [ -x "$TARGET_HOME/.local/bin/acc-agent-sessions" ] \
    && grep -q '^export ACC_SESSIONS=1' "$TARGET_HOME/.config/codex-agent-tracker/env" 2>/dev/null \
    && [ -f "$TARGET_HOME/.config/systemd/user/acc-agent-sessions-restore.service" ]
}

# uninstall_agent_sessions — remove the hotkey slot and disable session wrapping.
uninstall_agent_sessions() {
  local bin_dir="$TARGET_HOME/.local/bin"
  local env_file="$TARGET_HOME/.config/codex-agent-tracker/env"
  msg "Removing agent session list hotkey and disabling session wrapping"
  run_as_target rm -f "$bin_dir/acc-agent-sessions" "$bin_dir/acc-session-worktrees"
  run_as_target systemctl --user disable --now acc-agent-sessions-restore.service 2>/dev/null || true
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/acc-agent-sessions-restore.service"
  run_as_target systemctl --user daemon-reload 2>/dev/null || true
  if [ -f "$env_file" ]; then
    run_as_target sed -i '/^export ACC_SESSIONS=/d' "$env_file"
    run_as_target sed -i '/^export ACC_SESSIONS_RESTORE_ON_BOOT=/d' "$env_file"
  fi
  acc_hotkey_unregister "$ACC_SESSIONS_KEY_PATH"
}
