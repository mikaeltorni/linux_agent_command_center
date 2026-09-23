#!/usr/bin/env bash
# codex_fork_runtime.sh — Route ACC's isolated Codex providers through the
# shared source-build installer owned by linux_codex_claude_code_setup.

# acc_install_codex_fork_runtime PREFIX — Install the shared local fork binary
# into one provider's isolated prefix. The standalone setup dependency runs from
# ACC's core step first and publishes this helper at the stable user-level path.
acc_install_codex_fork_runtime() {
  local prefix="$1"
  local helper="${CODEX_FORK_HELPER_PATH:-$TARGET_HOME/.local/share/linux_codex_claude_code_setup/codex_fork_install.sh}"

  if [[ ! -r "$helper" ]]; then
    log "error" "Shared Codex fork installer is missing at $helper; rerun ACC so its standalone Codex setup dependency can install it"
    return 1
  fi
  # shellcheck source=/dev/null
  source "$helper"
  if ! declare -F codex_fork_install_to_prefix >/dev/null 2>&1; then
    log "error" "Shared Codex fork installer does not define codex_fork_install_to_prefix: $helper"
    return 1
  fi
  codex_fork_install_to_prefix "$prefix" >/dev/null
}
