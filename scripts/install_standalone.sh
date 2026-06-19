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
#   bash scripts/install_standalone.sh        # user-level install; apt steps skipped and reported
#   sudo bash scripts/install_standalone.sh   # full install including apt packages

set -euo pipefail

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
# The programming_prompts repo is cloned separately (installation_scripts workflow)
# into the target user's projects folder; it is the source of truth for shared
# agent skills (commit lives under plugins/commit-guidelines/skills/commit).
PROGRAMMING_PROMPTS_DIR="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
export PROGRAMMING_PROMPTS_DIR
AGENT_COMMAND_CENTER_PROGRAMMING_MD="${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-$SCRIPT_DIR/AGENTS.md}"
LM_STUDIO_VERSION="${LM_STUDIO_VERSION:-0.4.16-2}"
agent_command_center_apply_target_defaults

# Optional linked TTS announcements repository. Disabled by default because ACC
# owns its generated codex/qwen wrappers; linked installers must be explicitly
# opted in so they cannot replace those wrappers unexpectedly.
TTS_ANNOUNCEMENTS_DIR="${TTS_ANNOUNCEMENTS_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements}"
TTS_ANNOUNCEMENTS_REPO_URL="${TTS_ANNOUNCEMENTS_REPO_URL:-https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git}"
AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS="${AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS:-0}"

# Print a standalone installer status message.
msg() { printf '\n==> %s\n' "$*"; }

# Return success if the named command is available on PATH.
need_cmd() { command -v "$1" >/dev/null 2>&1; }

# Return success when running with root privileges.
is_root() { [ "$(id -u)" -eq 0 ]; }

# Root-only steps skipped during a non-root run; reported at the end.
SUDO_REQUIRED_STEPS=()

# Record a skipped root-only step for the final report.
note_sudo_required() {
  SUDO_REQUIRED_STEPS+=("$1")
  msg "SKIP (requires sudo): $1"
}

# Print all root-only steps skipped this run, if any.
report_sudo_required() {
  [ "${#SUDO_REQUIRED_STEPS[@]}" -eq 0 ] && return 0
  msg "The following steps still require root and were skipped:"
  printf '    - %s\n' "${SUDO_REQUIRED_STEPS[@]}"
  msg "Apply them with: sudo bash scripts/install_standalone.sh"
}

# Render a bash array (passed by name) as a TOML/JSON array string, e.g.
# CODEX_STATUS_LINE=(a b) -> ["a","b"]. Empty/unset arrays render as [].
toml_string_array() {
  local -n _arr="$1" 2>/dev/null || { printf '[]'; return 0; }
  local out="" item
  for item in "${_arr[@]:-}"; do
    [ -z "$item" ] && continue
    item="${item//\\/\\\\}"
    item="${item//\"/\\\"}"
    if [ -z "$out" ]; then
      out="\"$item\""
    else
      out="$out,\"$item\""
    fi
  done
  printf '[%s]' "$out"
}

# Run a command as the installation target user.
run_as_target() {
  if [ "$(id -un)" = "$TARGET_USER" ]; then
    env \
      HOME="$TARGET_HOME" \
      USER="$TARGET_USER" \
      LOGNAME="$TARGET_USER" \
      XDG_RUNTIME_DIR="$RUNTIME_DIR" \
      DBUS_SESSION_BUS_ADDRESS="$USER_BUS" \
      DISPLAY="$DISPLAY_VAL" \
      "$@"
  else
    sudo -H -u "$TARGET_USER" env \
      HOME="$TARGET_HOME" \
      USER="$TARGET_USER" \
      LOGNAME="$TARGET_USER" \
      XDG_RUNTIME_DIR="$RUNTIME_DIR" \
      DBUS_SESSION_BUS_ADDRESS="$USER_BUS" \
      DISPLAY="$DISPLAY_VAL" \
      "$@"
  fi
}

# Install required apt packages (skipped with a notice when not root).
apt_install() {
  local missing=() pkg
  for pkg in "$@"; do
    dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  [ "${#missing[@]}" -eq 0 ] && return 0
  if ! is_root; then
    note_sudo_required "apt install ${missing[*]}"
    return 0
  fi
  if [ "$APT_UPDATED" -eq 0 ]; then
    apt-get update
    APT_UPDATED=1
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing[@]}"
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

# Optionally install TTS announcement hooks from the dedicated linked repo.
install_tts_announcements() {
  if [ "$AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS" != "1" ]; then
    msg "Skipping optional linked TTS announcements installer (set AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1 to run it)"
    return 0
  fi

  if [ ! -d "$TTS_ANNOUNCEMENTS_DIR/.git" ]; then
    msg "Cloning TTS announcements repository..."
    run_as_target mkdir -p "$(dirname "$TTS_ANNOUNCEMENTS_DIR")"
    run_as_target git clone "$TTS_ANNOUNCEMENTS_REPO_URL" "$TTS_ANNOUNCEMENTS_DIR" || {
      msg "TTS announcements repository clone failed; skipping linked installer"
      return 0
    }
  fi

  if [ -f "$TTS_ANNOUNCEMENTS_DIR/install.sh" ]; then
    msg "Installing TTS announcement hooks..."
    run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" || true
  else
    msg "TTS announcements installer not found at '$TTS_ANNOUNCEMENTS_DIR/install.sh'; skipping"
  fi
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
  # codex_agent_tracker.sh defines helpers (e.g. prewarm_codex_agent_tracker_start_voices)
  # that qwen_codex.sh's install_codex_notify_hook relies on, so source it first.
  # shellcheck source=/dev/null
  source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"
  install_codex_cli
  install_codex_notify_hook
  refresh_qwen_notify_hook
  install_shared_codex_skills
  install_claude_code
  configure_codex_agent_tracker
  retire_numbered_codex_local_wrappers
  install_tts_announcements
  report_sudo_required
  msg "Agent Command Center installed. Restart shells or source ~/.config/codex-agent-tracker/env."
}

main "$@"
