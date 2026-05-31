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
AGENT_COMMAND_CENTER_WORKSPACE_COUNT="${AGENT_COMMAND_CENTER_WORKSPACE_COUNT:-8}"
AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
AGENT_COMMAND_CENTER_DIR="${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}"
AGENT_COMMAND_CENTER_PROGRAMMING_MD="${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-$SCRIPT_DIR/AGENTS.md}"
QWEN_CODEX_HOME="${QWEN_CODEX_HOME:-$TARGET_HOME/.codex-qwen}"
QWEN_CODEX_NPM_PREFIX="${QWEN_CODEX_NPM_PREFIX:-$TARGET_HOME/.local/codex-qwen}"
QWEN_CODEX_LMSTUDIO_MODEL="${QWEN_CODEX_LMSTUDIO_MODEL:-${LMSTUDIO_CODING_AGENT_MODEL:-unsloth/qwen3.6-35b-a3b}}"
QWEN_CODEX_AUTOCOMPLETE_LMSTUDIO_MODEL="${QWEN_CODEX_AUTOCOMPLETE_LMSTUDIO_MODEL:-${LMSTUDIO_AUTOCOMPLETE_MODEL:-qwen2.5-coder-1.5b-instruct}}"
QWEN_CODEX_LOCAL_PROVIDER="${QWEN_CODEX_LOCAL_PROVIDER:-lmstudio}"
QWEN_CODEX_TTS_VOICE="${QWEN_CODEX_TTS_VOICE:-af_heart}"
QWEN_CODEX_REASONING_EFFORT="${QWEN_CODEX_REASONING_EFFORT:-high}"
QWEN_CODEX_WRAPPER_COUNT="${QWEN_CODEX_WRAPPER_COUNT:-10}"
FREELLMAPI_BASE_URL="${FREELLMAPI_BASE_URL:-http://localhost:3001/v1}"
FREELLMAPI_MODEL="${FREELLMAPI_MODEL:-auto}"
FREELLMAPI_TTS_VOICE="${FREELLMAPI_TTS_VOICE:-af_heart}"
FREELLMAPI_WRAPPER_COUNT="${FREELLMAPI_WRAPPER_COUNT:-10}"
CODEX_TTS_VOICE="${CODEX_TTS_VOICE:-af_bella}"
CODEX_WRAPPER_COUNT="${CODEX_WRAPPER_COUNT:-10}"
LM_STUDIO_VERSION="${LM_STUDIO_VERSION:-0.4.9-1}"
LMSTUDIO_USER_SERVICE_NAME="${LMSTUDIO_USER_SERVICE_NAME:-lmstudio-serve.service}"
LMSTUDIO_SERVER_START_EXTRA="${LMSTUDIO_SERVER_START_EXTRA:-}"
LMSTUDIO_DAEMON_SETTLE_SECONDS="${LMSTUDIO_DAEMON_SETTLE_SECONDS:-8}"

msg() { printf '\n==> %s\n' "$*"; }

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

apt_install() {
  if [ "$APT_UPDATED" -eq 0 ]; then
    apt-get update
    APT_UPDATED=1
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y "$@"
}

reload_systemd_daemon() {
  run_as_target systemctl --user daemon-reload || true
}

enable_systemd_service() {
  local service_name="$1"
  run_as_target systemctl --user daemon-reload || true
  run_as_target systemctl --user enable "$service_name" || true
  run_as_target systemctl --user start "$service_name" || true
}

generate_agent_wrappers() {
  msg "Generating optional numbered Codex and Local wrapper scripts"
  run_as_target env \
    PYTHONPATH="$SCRIPT_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    CODEX_TTS_VOICE="$CODEX_TTS_VOICE" \
    CODEX_WRAPPER_COUNT="$CODEX_WRAPPER_COUNT" \
    python3 "$SCRIPT_DIR/scripts/generate_codex_wrappers.py"

  run_as_target env \
    PYTHONPATH="$SCRIPT_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    QWEN_CODEX_HOME="$QWEN_CODEX_HOME" \
    QWEN_CODEX_NPM_PREFIX="$QWEN_CODEX_NPM_PREFIX" \
    QWEN_CODEX_LMSTUDIO_MODEL="$QWEN_CODEX_LMSTUDIO_MODEL" \
    QWEN_CODEX_LOCAL_PROVIDER="$QWEN_CODEX_LOCAL_PROVIDER" \
    QWEN_CODEX_TTS_VOICE="$QWEN_CODEX_TTS_VOICE" \
    QWEN_CODEX_REASONING_EFFORT="$QWEN_CODEX_REASONING_EFFORT" \
    QWEN_CODEX_WRAPPER_COUNT="$QWEN_CODEX_WRAPPER_COUNT" \
    python3 "$SCRIPT_DIR/scripts/generate_qwen_wrappers.py"

  run_as_target env \
    PYTHONPATH="$SCRIPT_DIR" \
    TARGET_HOME="$TARGET_HOME" \
    FREELLMAPI_BASE_URL="$FREELLMAPI_BASE_URL" \
    FREELLMAPI_MODEL="$FREELLMAPI_MODEL" \
    FREELLMAPI_TTS_VOICE="$FREELLMAPI_TTS_VOICE" \
    FREELLMAPI_WRAPPER_COUNT="$FREELLMAPI_WRAPPER_COUNT" \
    python3 "$SCRIPT_DIR/scripts/generate_api_wrappers.py"
}

main() {
  msg "Installing Agent Command Center for $TARGET_USER"
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/lm_studio.sh"
  configure_lm_studio_local_agents
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"
  configure_codex_agent_tracker
  generate_agent_wrappers
  msg "Agent Command Center installed. Restart shells or source ~/.config/codex-agent-tracker/env."
}

main "$@"
