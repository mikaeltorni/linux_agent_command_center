#!/usr/bin/env bash
# nuke_codex.sh — Complete removal of all Codex and related installations
#
# This script removes:
#   - Global and local NPM Codex packages (@openai/codex)
#   - All Codex wrapper scripts (codex, qwen, api, ca, cr, qa, qr, fla, fr, acc)
#   - Numbered Codex wrappers (codex1-10, qwen1-10, api1-10)
#   - Codex configuration and data directories (.codex, .codex-qwen, .codex-api)
#   - Agent-command-center tracker and related binaries
#   - LMStudio user service and configuration
#   - Codex autostart entries
#   - Backup and test files
#
# Usage: sudo bash nuke_codex.sh
#        (or bash nuke_codex.sh for user-only removals)
#
# Note: This script requires sudo for global NPM package removal.

set -euo pipefail

# Configuration
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"

echo "=== Starting complete Codex removal ==="

# Remove global NPM Codex package (requires sudo)
if command -v npm >/dev/null 2>&1; then
    echo "Removing global NPM Codex package..."
    if [ "$(id -u)" -eq 0 ]; then
        npm uninstall -g @openai/codex || echo "Warning: Failed to remove global Codex package"
    else
        echo "Skipping global NPM removal (run with sudo for complete removal)"
    fi
fi

# Remove local NPM installations
echo "Removing local NPM Codex installations..."
rm -rf "$TARGET_HOME/.local/codex-qwen" "$TARGET_HOME/.local/node" "$TARGET_HOME/.npm-global"

# Remove Codex wrapper scripts
echo "Removing Codex wrapper scripts..."
rm -f "$TARGET_HOME/.local/bin/"{codex,qwen,api,ca,cr,qa,qr,fla,fr,acc}*
rm -f "$TARGET_HOME/.local/bin/"{codex,qwen,api}{1..10}

# Remove Codex configuration and data directories
echo "Removing Codex configuration and data directories..."
rm -rf "$TARGET_HOME/.codex" "$TARGET_HOME/.codex-qwen" "$TARGET_HOME/.codex-api"

# Remove agent-command-center tracker and related files
echo "Removing agent-command-center tracker..."
rm -f "$TARGET_HOME/.local/bin/"{codex-agent-tracker,agent-command-center}*

# Remove Codex autostart entries
echo "Removing Codex autostart entries..."
rm -f "$TARGET_HOME/.config/autostart/"*{codex,agent}*.desktop

# Stop and disable LMStudio user service
echo "Stopping and disabling LMStudio user service..."
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user stop lmstudio-serve.service 2>/dev/null || true
    systemctl --user disable lmstudio-serve.service 2>/dev/null || true
    rm -f "$TARGET_HOME/.config/systemd/user/lmstudio-serve.service"
fi

# Remove remaining Codex remnants
echo "Removing remaining Codex remnants..."
rm -rf "$TARGET_HOME/.codex-qwen.bak" "$TARGET_HOME/tmp_test_codex_home"

# Final verification
echo "=== Verification ==="
echo "Checking for remaining Codex installations..."

# Check npm packages
if command -v npm >/dev/null 2>&1; then
    if npm list -g @openai/codex 2>/dev/null | grep -q "@openai/codex"; then
        echo "⚠ Warning: Global Codex package still present"
    else
        echo "✓ No global Codex package found"
    fi
else
    echo "? npm not available for package check"
fi

# Check wrapper scripts
if ls "$TARGET_HOME/.local/bin/"{codex,qwen,api,ca,cr,qa,qr,fla,fr,acc}* 2>/dev/null | head -1 | grep -q .; then
    echo "⚠ Warning: Some Codex wrapper scripts remain"
else
    echo "✓ No Codex wrapper scripts found"
fi

# Check config directories
if [ -d "$TARGET_HOME/.codex" ] || [ -d "$TARGET_HOME/.codex-qwen" ] || [ -d "$TARGET_HOME/.codex-api" ]; then
    echo "⚠ Warning: Some Codex config directories remain"
else
    echo "✓ No Codex config directories found"
fi

echo "=== Codex removal complete ==="
echo "Note: LMStudio binaries in $TARGET_HOME/.lmstudio/ were preserved"
echo "      (they may be used by other applications)"
echo ""
echo "To remove LMStudio as well, run:"
echo "  rm -rf $TARGET_HOME/.lmstudio"