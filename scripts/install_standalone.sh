#!/usr/bin/env bash
# install_standalone.sh — Install Agent Command Center without installation_scripts.
#
# Components:
#   - msg(): Small status logger for setup progress.
#   - run_as_target(): Executes filesystem and user-service operations as the
#     target desktop user.
#   - apt_install(): Installs required runtime packages.
#   - main(): Configures tracker binaries, tmux services, shell helpers, and
#     wrapper scripts by reusing lib/codex_agent_tracker.sh.
#
# Usage:
#   sudo bash scripts/install_standalone.sh

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  printf 'Please run with sudo: sudo bash scripts/install_standalone.sh\n' >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_DIR="$SCRIPT_DIR/configs"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/configs/lmstudio/defaults.sh"
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_UID="$(id -u "$TARGET_USER")"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
RUNTIME_DIR="/run/user/${TARGET_UID}"
DISPLAY_VAL="${DISPLAY:-:0}"
USER_BUS="unix:path=${RUNTIME_DIR}/bus"
APT_UPDATED=0

CODEX_AGENT_TRACKER_TMUX_SESSION="${CODEX_AGENT_TRACKER_TMUX_SESSION:-codex_agents}"
CODEX_AGENT_TRACKER_SERVICE_NAME="${CODEX_AGENT_TRACKER_SERVICE_NAME:-codex-agent-tracker-tmux.service}"
CODEX_AGENT_TRACKER_COMMAND="${CODEX_AGENT_TRACKER_COMMAND:-codex-agent-tracker}"
CODEX_AGENT_TRACKER_STATE_DIR="${CODEX_AGENT_TRACKER_STATE_DIR:-$TARGET_HOME/.local/state/codex-agent-tracker}"
AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION:-agent_command_center}"
AGENT_COMMAND_CENTER_SERVICE_NAME="${AGENT_COMMAND_CENTER_SERVICE_NAME:-agent-command-center-tmux.service}"
AGENT_COMMAND_CENTER_COMMAND="${AGENT_COMMAND_CENTER_COMMAND:-agent-command-center}"
AGENT_COMMAND_CENTER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR:-$CODEX_AGENT_TRACKER_STATE_DIR}"
AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
AGENT_COMMAND_CENTER_DIR="${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}"
AGENT_COMMAND_CENTER_PROGRAMMING_MD="${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-$SCRIPT_DIR/AGENTS.md}"
LM_STUDIO_VERSION="${LM_STUDIO_VERSION:-0.4.16-2}"
agent_command_center_apply_target_defaults

# Print a standalone installer status message.
msg() { printf '\n==> %s\n' "$*"; }

# Run a command as the installation target user.
run_as_target() {
  sudo -H -u "$TARGET_USER" env \
    HOME="$TARGET_HOME" \
    USER="$TARGET_USER" \
    LOGNAME="$TARGET_USER" \
    XDG_RUNTIME_DIR="$RUNTIME_DIR" \
    DBUS_SESSION_BUS_ADDRESS="$USER_BUS" \
    DISPLAY="$DISPLAY_VAL" \
    "$@"
}

# Install required apt packages.
apt_install() {
  if [ "$APT_UPDATED" -eq 0 ]; then
    apt-get update
    APT_UPDATED=1
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y "$@"
}

# Reload the target user systemd manager.
reload_systemd_daemon() {
  run_as_target systemctl --user daemon-reload || true
}

# Enable and start a target user service.
enable_systemd_service() {
  local service_name="$1"
  run_as_target systemctl --user daemon-reload || true
  run_as_target systemctl --user enable "$service_name" || true
  run_as_target systemctl --user start "$service_name" || true
}

# Remove retired numbered local wrappers.
retire_numbered_codex_local_wrappers() {
  msg "Removing retired numbered Codex and Local wrapper scripts"
  local index
  for index in {1..10}; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/codex${index}" "$TARGET_HOME/.local/bin/qwen${index}"
  done
}

# Generate configured agent wrapper scripts.
generate_agent_wrappers() {
  msg "Generating optional numbered API wrapper scripts"
  retire_numbered_codex_local_wrappers

  run_as_target env \
    PYTHONPATH="$SCRIPT_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    FREELLMAPI_BASE_URL="$FREELLMAPI_BASE_URL" \
    FREELLMAPI_MODEL="$FREELLMAPI_MODEL" \
    FREELLMAPI_TTS_VOICE="$FREELLMAPI_TTS_VOICE" \
    FREELLMAPI_WRAPPER_COUNT="$FREELLMAPI_WRAPPER_COUNT" \
    python3 "$SCRIPT_DIR/scripts/generate_api_wrappers.py"
}

# Run the standalone installer entry point.
main() {
  msg "Installing Agent Command Center for $TARGET_USER"
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/lm_studio.sh"
  configure_lm_studio_local_agents
  install_lmstudio_config_assets
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/qwen_codex.sh"
  install_codex_cli
  install_codex_notify_hook
  install_shared_codex_skills
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"
  install_claude_code
  configure_codex_agent_tracker
  generate_agent_wrappers
  msg "Agent Command Center installed. Restart shells or source ~/.config/codex-agent-tracker/env."
}

main "$@"
