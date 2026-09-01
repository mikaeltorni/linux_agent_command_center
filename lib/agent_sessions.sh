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
ACC_SESSIONS_KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/"
ACC_SESSIONS_GSETTINGS_SCHEMA="org.gnome.settings-daemon.plugins.media-keys"

# configure_agent_sessions — enable wrapped launches and register Super+S.
configure_agent_sessions() {
  msg "Configuring agent tmux sessions and Super+S session list"

  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local env_file="$config_dir/env"
  local scripts_source="${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}/scripts"
  if [ ! -d "$scripts_source" ]; then
    scripts_source="$SCRIPT_DIR/scripts"
  fi

  run_as_target mkdir -p "$bin_dir" "$config_dir"
  run_as_target install -D -m 0644 "$scripts_source/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0644 "$scripts_source/acc_workspace_placement.py" "$bin_dir/acc_workspace_placement.py"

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

  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local restore_service="$systemd_dir/acc-agent-sessions-restore.service"
  run_as_target mkdir -p "$systemd_dir"

  if [ -f "$env_file" ]; then
    if ! run_as_target grep -q '^export AGENT_COMMAND_CENTER_SESSIONS=' "$env_file" 2>/dev/null; then
      run_as_target tee -a "$env_file" >/dev/null <<'EOF'
export AGENT_COMMAND_CENTER_SESSIONS=1
EOF
    else
      run_as_target sed -i 's/^export AGENT_COMMAND_CENTER_SESSIONS=.*/export AGENT_COMMAND_CENTER_SESSIONS=1/' "$env_file"
    fi
    if ! run_as_target grep -q '^export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=' "$env_file" 2>/dev/null; then
      run_as_target tee -a "$env_file" >/dev/null <<'EOF'
export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=0
EOF
    else
      run_as_target sed -i 's/^export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=.*/export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=0/' "$env_file"
    fi
  else
    run_as_target tee "$env_file" >/dev/null <<'EOF'
export AGENT_COMMAND_CENTER_SESSIONS=1
export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=0
EOF
  fi

  run_as_target tee "$restore_service" >/dev/null <<EOF
[Unit]
Description=ACC session registry check after login (restore only when RESTORE_ON_BOOT=1)
After=graphical-session.target

[Service]
Type=oneshot
Environment=HOME=${TARGET_HOME}
ExecStart=/bin/bash -lc 'if [ -f "${config_dir}/env" ]; then . "${config_dir}/env"; fi; exec "${bin_dir}/agent-command-center" sessions restore'
RemainAfterExit=yes

[Install]
WantedBy=graphical-session.target
EOF
  reload_systemd_daemon
  enable_systemd_service "acc-agent-sessions-restore.service"

  if command -v gsettings >/dev/null 2>&1; then
    local existing custom merged found=""
    existing="$(run_as_target gsettings get "$ACC_SESSIONS_GSETTINGS_SCHEMA" custom-keybindings 2>/dev/null || true)"
    if [ -n "$existing" ] && [ "$existing" != "@as []" ]; then
      while IFS= read -r custom; do
        custom="${custom//\'/}"
        [ -n "$custom" ] || continue
        if [ "$custom" = "$ACC_SESSIONS_KEY_PATH" ]; then
          found=1
          break
        fi
        merged="${merged:+$merged, }'$custom'"
      done < <(printf '%s' "$existing" | tr -d '[]' | tr ',' '\n' | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")
    fi
    if [ -z "$found" ]; then
      merged="${merged:+$merged, }'$ACC_SESSIONS_KEY_PATH'"
      run_as_target gsettings set "$ACC_SESSIONS_GSETTINGS_SCHEMA" custom-keybindings "[$merged]"
    fi
    run_as_target gsettings set "${ACC_SESSIONS_GSETTINGS_SCHEMA}.custom-keybinding:${ACC_SESSIONS_KEY_PATH}" name 'ACC Agent Sessions'
    run_as_target gsettings set "${ACC_SESSIONS_GSETTINGS_SCHEMA}.custom-keybinding:${ACC_SESSIONS_KEY_PATH}" binding '<Super>s'
    run_as_target gsettings set "${ACC_SESSIONS_GSETTINGS_SCHEMA}.custom-keybinding:${ACC_SESSIONS_KEY_PATH}" command "/bin/bash ${bin_dir}/acc-agent-sessions"
    msg "Registered Super+S to open the agent session list"
  else
    msg "gsettings not available; skipped Super+S registration (use acc-agent-sessions manually)"
  fi
}

# detect_agent_sessions — true when session wrapping and the list helper exist.
detect_agent_sessions() {
  [ -x "$TARGET_HOME/.local/bin/acc-agent-sessions" ] \
    && grep -q '^export AGENT_COMMAND_CENTER_SESSIONS=1' "$TARGET_HOME/.config/codex-agent-tracker/env" 2>/dev/null \
    && [ -f "$TARGET_HOME/.config/systemd/user/acc-agent-sessions-restore.service" ]
}

# uninstall_agent_sessions — remove the hotkey slot and disable session wrapping.
uninstall_agent_sessions() {
  local bin_dir="$TARGET_HOME/.local/bin"
  local env_file="$TARGET_HOME/.config/codex-agent-tracker/env"
  msg "Removing agent session list hotkey and disabling session wrapping"
  run_as_target rm -f "$bin_dir/acc-agent-sessions"
  run_as_target systemctl --user disable --now acc-agent-sessions-restore.service 2>/dev/null || true
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/acc-agent-sessions-restore.service"
  run_as_target systemctl --user daemon-reload 2>/dev/null || true
  if [ -f "$env_file" ]; then
    run_as_target sed -i '/^export AGENT_COMMAND_CENTER_SESSIONS=/d' "$env_file"
    run_as_target sed -i '/^export AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT=/d' "$env_file"
  fi
  if command -v gsettings >/dev/null 2>&1; then
    local existing custom merged=""
    existing="$(run_as_target gsettings get "$ACC_SESSIONS_GSETTINGS_SCHEMA" custom-keybindings 2>/dev/null || true)"
    if [ -n "$existing" ] && [ "$existing" != "@as []" ]; then
      while IFS= read -r custom; do
        custom="${custom//\'/}"
        [ -n "$custom" ] || continue
        [ "$custom" = "$ACC_SESSIONS_KEY_PATH" ] && continue
        merged="${merged:+$merged, }'$custom'"
      done < <(printf '%s' "$existing" | tr -d '[]' | tr ',' '\n' | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")
      if [ -n "$merged" ]; then
        run_as_target gsettings set "$ACC_SESSIONS_GSETTINGS_SCHEMA" custom-keybindings "[$merged]"
      else
        run_as_target gsettings set "$ACC_SESSIONS_GSETTINGS_SCHEMA" custom-keybindings "[]"
      fi
      run_as_target gsettings reset-recursively "${ACC_SESSIONS_GSETTINGS_SCHEMA}.custom-keybinding:${ACC_SESSIONS_KEY_PATH}" 2>/dev/null || true
    fi
  fi
}
