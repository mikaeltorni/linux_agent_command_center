#!/usr/bin/env bash
# codex_main_runtime.sh — Keep ACC's isolated providers on the same npm Codex
# version as the main Codex installation owned by linux_codex_claude_code_setup.

# acc_main_codex_version — Print the semantic version reported by the main
# Codex binary. CODEX_MAIN_NPM_PREFIX may override its standard npm prefix for
# tests or non-default installations.
acc_main_codex_version() {
  local main_prefix="${CODEX_MAIN_NPM_PREFIX:-$TARGET_HOME/.local/share/linux_codex_claude_code_setup/npm}"
  local main_binary="$main_prefix/bin/codex"
  local version_output version

  if [[ ! -x "$main_binary" ]]; then
    log "error" "Main Codex binary is missing at $main_binary; rerun the standalone Codex setup first"
    return 1
  fi

  version_output="$(run_as_target env CODEX_AGENT_SKIP_TRACKER=1 "$main_binary" --version 2>/dev/null)" || {
    log "error" "Unable to read the main Codex version from $main_binary"
    return 1
  }
  version="$(grep -Eo '[0-9]+\.[0-9]+\.[0-9]+([+-][0-9A-Za-z.-]+)?' <<<"$version_output" | head -n1)"
  if [[ -z "$version" ]]; then
    log "error" "Main Codex returned an unrecognized version: $version_output"
    return 1
  fi
  if [[ "$version" == "0.0.0" ]]; then
    log "error" "Refusing unsupported main Codex version 0.0.0; rerun the standalone Codex setup to replace it from npm"
    return 1
  fi
  printf '%s\n' "$version"
}

# acc_install_main_codex_runtime PREFIX — Install the exact main Codex npm
# version into one provider's isolated prefix without deleting provider data.
acc_install_main_codex_runtime() {
  local prefix="$1"
  local version

  if ! run_as_target bash -lc 'command -v npm >/dev/null 2>&1'; then
    log "error" "npm is unavailable; install the Node.js 22 runtime before the isolated Codex providers"
    return 1
  fi
  version="$(acc_main_codex_version)" || return 1
  log "info" "Installing Codex $version from npm into isolated prefix $prefix"
  run_as_target mkdir -p "$prefix"
  run_as_target timeout 900 npm install -g --prefix "$prefix" "@openai/codex@$version" </dev/null
}
