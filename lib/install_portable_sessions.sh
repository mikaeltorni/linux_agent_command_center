# Install portable sessions from either ACC runtime installation path.
# Parameters: source - directory containing the ACC scripts.
# Returns: zero after installing the runtime or nonzero on failure.
install_portable_sessions() {
  printf 'source=%s\n' "$1" >&2
  local source="$1" module
  for module in "$source"/portable_*.py; do
    run_as_target install -D -m 0644 "$module" "$TARGET_HOME/.local/bin/${module##*/}" || return 1
  done
  printf '%s\n' "${source%/scripts}" | run_as_target tee "$TARGET_HOME/.local/bin/acc-transfer-source" >/dev/null || return 1
  printf '0\n' >&2
}
