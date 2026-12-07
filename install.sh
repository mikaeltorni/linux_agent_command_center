#!/usr/bin/env bash
# install.sh — Agent Command Center Installer (Entry Point)
#
# This is the entry point for the agent_command_center repository.
# It delegates to scripts/install_standalone.sh which handles:
#   - LM Studio configuration and local agents
#   - Codex agent tracker setup
#   - API wrapper script generation
#
# Usage: bash install.sh        # user-level install; apt steps skipped and reported
#        sudo bash install.sh   # full install including apt packages

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ ! -f "$SCRIPT_DIR/scripts/install_standalone.sh" ]; then
  echo "Error: scripts/install_standalone.sh not found in linux_agent_command_center"
  exit 1
fi

# Run the standalone installer (it handles its own privilege checks)
exec bash "$SCRIPT_DIR/scripts/install_standalone.sh" "$@"
