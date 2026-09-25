#!/usr/bin/env bash
# Reuse the Codex fork binary and revision check owned by the standalone CLI
# installer for ACC's isolated NVIDIA provider.

# acc_install_main_codex_runtime PREFIX — Copy the built Codex fork main
# revision into an ACC provider prefix while preserving the provider's home.
acc_install_main_codex_runtime() {
  local prefix="$1"
  local helper="$TARGET_HOME/.local/share/linux_codex_claude_code_setup/codex_fork_install.sh"
  if [ ! -r "$helper" ]; then
    log error "Codex fork build helper is missing at $helper; install codex_cli first"
    return 1
  fi
  source "$helper"
  codex_fork_install_to_prefix "$prefix" >/dev/null
}
