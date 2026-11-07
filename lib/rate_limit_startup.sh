#!/usr/bin/env bash
# Optional graphical-login startup for the Codex account rate-limit probe.

# configure_rate_limit_startup — install and enable the graphical-login unit.
# Parameters: none; uses TARGET_HOME, SCRIPT_DIR, and AGENT_COMMAND_CENTER_DIR.
# Returns: 0 when the unit is installed and enabled; otherwise 1.
configure_rate_limit_startup() {
  printf 'parameters=none\n' >&2
  local bin_dir="$TARGET_HOME/.local/bin"
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local env_file="$config_dir/env"
  local service_name="acc-rate-limit-startup.service"
  local service_file="$TARGET_HOME/.config/systemd/user/$service_name"
  local working_dir="${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}"
  local escaped_working_dir="${working_dir// /\\x20}"
  local tracker_service="${AGENT_COMMAND_CENTER_SERVICE_NAME:-agent-command-center-tmux.service}"

  if ! run_as_target mkdir -p "${service_file%/*}"; then
    printf '1\n' >&2
    return 1
  fi
  if ! run_as_target tee "$service_file" >/dev/null <<EOF
[Unit]
Description=Codex account boot rate-limit probes (acc s)
After=graphical-session.target ${tracker_service}
StartLimitIntervalSec=600
StartLimitBurst=5

[Service]
Type=oneshot
Restart=on-failure
RestartSec=60
Environment="HOME=${TARGET_HOME}"
Environment="PATH=${bin_dir}:/usr/local/bin:/usr/bin:/bin"
WorkingDirectory=${escaped_working_dir}
ExecStart=/bin/bash -c 'if [ -f "${env_file}" ]; then . "${env_file}"; fi; exec "${bin_dir}/acc" s'
RemainAfterExit=yes

[Install]
WantedBy=graphical-session.target
EOF
  then
    printf '1\n' >&2
    return 1
  fi

  if declare -F reload_systemd_daemon >/dev/null 2>&1; then
    if ! reload_systemd_daemon; then
      printf '1\n' >&2
      return 1
    fi
  elif ! run_as_target systemctl --user daemon-reload; then
    printf '1\n' >&2
    return 1
  fi
  if ! run_as_target systemctl --user enable "$service_name"; then
    msg "Could not enable $service_name; it can be enabled after the user manager is available"
    printf '1\n' >&2
    return 1
  fi
  msg "Enabled $service_name for graphical login"
  printf '0\n' >&2
  return 0
}

# detect_rate_limit_startup — report whether the startup unit is installed.
# Parameters: none; uses TARGET_HOME.
# Returns: 0 when the unit file exists; otherwise 1.
detect_rate_limit_startup() {
  printf 'parameters=none\n' >&2
  local service_file="$TARGET_HOME/.config/systemd/user/acc-rate-limit-startup.service"
  if [ -f "$service_file" ]; then
    printf '0\n' >&2
    return 0
  fi
  printf '1\n' >&2
  return 1
}

# uninstall_rate_limit_startup — disable the unit and remove its service file.
# Parameters: none; uses TARGET_HOME.
# Returns: 0 when removed; otherwise 1 if the service file cannot be removed.
uninstall_rate_limit_startup() {
  printf 'parameters=none\n' >&2
  local service_name="acc-rate-limit-startup.service"
  local service_file="$TARGET_HOME/.config/systemd/user/$service_name"

  run_as_target systemctl --user disable --now "$service_name" >/dev/null 2>&1 || true
  if ! run_as_target rm -f "$service_file"; then
    printf '1\n' >&2
    return 1
  fi
  run_as_target systemctl --user daemon-reload >/dev/null 2>&1 || true
  msg "Removed $service_name"
  printf '0\n' >&2
  return 0
}
