#!/usr/bin/env bash
# acc_rust_tools.sh - Build and install the native ACC tools.
#
# Components:
#   - acc_ensure_cargo(): find the user's cargo, or install the pinned toolchain.
#   - acc_build_rust_tool(): build the requested release targets together.
#   - acc_install_rust_tool(): build one binary and install a copy of it.
#   - acc_install_tracker_library(): install the library before the scripts that call it.
#   - acc_install_tracker_tools(): install the programs the tracker runs.
#
# Builds run as the target user and need no sudo. Cargo rebuilds only changed
# sources, so a repeated install costs a fraction of a second.
#
# Depends on: msg, run_as_target, TARGET_HOME.

ACC_RUST_TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Pinned rustup release. Plain constants on purpose: the environment must not
# be able to weaken or disable the checksum verification.
RUSTUP_INIT_VERSION=1.29.3
RUSTUP_INIT_TARGET=x86_64-unknown-linux-gnu
RUSTUP_INIT_BASE_URL="https://static.rust-lang.org/rustup/archive/$RUSTUP_INIT_VERSION/$RUSTUP_INIT_TARGET"
RUSTUP_INIT_SHA256=b1c8cb14e30889e7e2999e6b69e62d9e9b9ffc0f4df8180564d306d9680e6c55

# acc_bootstrap_rustup - Install Rust from the verified, pinned rustup release.
# Parameters: none.
# Returns: 0 when cargo is installed, 1 when a download or check fails.
acc_bootstrap_rustup() {
  printf 'version=%s home=%s\n' "$RUSTUP_INIT_VERSION" "$TARGET_HOME" >&2
  local directory digest
  if [[ "$(uname -m)" != x86_64 ]]; then
    msg "ERROR: Install Rust with rustup first; no pinned release for $(uname -m)."
    return 1
  fi
  directory="$(mktemp -d)" || return 1
  if ! curl --proto '=https' --tlsv1.2 -fsSL "$RUSTUP_INIT_BASE_URL/rustup-init" -o "$directory/rustup-init"; then
    rm -rf "$directory"
    msg "ERROR: Could not download the Rust toolchain installer."
    return 1
  fi
  digest="$(sha256sum "$directory/rustup-init")"
  if [[ "${digest%% *}" != "$RUSTUP_INIT_SHA256" ]]; then
    rm -rf "$directory"
    msg "ERROR: The Rust toolchain installer failed its SHA-256 check."
    return 1
  fi
  chmod 755 "$directory" "$directory/rustup-init"
  if ! run_as_target env CARGO_HOME="$TARGET_HOME/.cargo" RUSTUP_HOME="$TARGET_HOME/.rustup" \
    "$directory/rustup-init" -y --default-toolchain stable --profile minimal --no-modify-path >&2; then
    rm -rf "$directory"
    msg "ERROR: The Rust toolchain installer failed."
    return 1
  fi
  rm -rf "$directory"
  printf '0\n' >&2
}

# acc_ensure_cargo - Find cargo, installing it for the user when it is missing.
# Parameters: none.
# Returns: 0 after printing the cargo path, 1 when no toolchain is available.
acc_ensure_cargo() {
  printf 'home=%s\n' "$TARGET_HOME" >&2
  local cargo
  cargo="$(command -v cargo 2>/dev/null || true)"
  if [[ -x "$TARGET_HOME/.cargo/bin/cargo" ]]; then
    cargo="$TARGET_HOME/.cargo/bin/cargo"
  elif [[ -z "$cargo" ]]; then
    acc_bootstrap_rustup || return 1
    cargo="$TARGET_HOME/.cargo/bin/cargo"
  fi
  printf '%s\n' "$cargo"
}

# Build the requested tools under one Cargo build lock and job limit.
# Parameters: $@ - binary names or libacc_tools.so for the shared library.
# Returns: 0 when all requested artifacts are current, 1 otherwise.
acc_build_rust_tool() {
  printf 'targets=%s\n' "$*" >&2
  local binary cargo status=1
  local -a products=()
  for binary in "$@"; do
    case "$binary" in
      lib*.so) products+=(--lib) ;;
      *) products+=(--bin "$binary") ;;
    esac
  done
  if cargo="$(acc_ensure_cargo)" && run_as_target env PATH="$(dirname "$cargo"):$PATH" \
      "$cargo" build --release --locked --manifest-path "$ACC_RUST_TOOLS_DIR/Cargo.toml" \
      --target-dir "$ACC_RUST_TOOLS_DIR/target" "${products[@]}" >&2; then
    status=0
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# acc_install_rust_tool - Build one native tool and install it.
# An installed copy stays in place when a rebuild fails, so an offline login
# refresh cannot break a working service.
# Parameters: $1 - binary name; $2 - destination file.
# Returns: 0 when the destination holds a usable binary, 1 otherwise.
acc_install_rust_tool() {
  printf 'binary=%s destination=%s\n' "$1" "$2" >&2
  local binary="$1" destination="$2"
  if acc_build_rust_tool "$binary"; then
    run_as_target install -D -m 0755 "$ACC_RUST_TOOLS_DIR/target/release/$binary" "$destination" || return 1
  elif [[ -x "$destination" ]]; then
    msg "WARN: Could not rebuild $binary; keeping the installed copy."
  else
    msg "ERROR: Could not build $binary. It needs Rust, a C compiler (build-essential) and network access."
    return 1
  fi
  printf '0\n' >&2
}

# acc_install_tracker_library - Build and install the library that the Python scripts call.
# Call this before any script is replaced. New scripts need the library of the same version, so a
# failed build must stop the install instead of keeping an old copy.
# Parameters: $1 - directory that holds codex-agent-tracker.
# Returns: 0 when the library is current, 1 otherwise; the installed files are then unchanged.
acc_install_tracker_library() {
  printf 'directory=%s\n' "$1" >&2
  if ! acc_build_rust_tool libacc_tools.so; then
    msg "ERROR: Could not build libacc_tools.so, so Agent Command Center was not updated. The installed version still works. It needs Rust, a C compiler (build-essential) and network access."
    return 1
  fi
  run_as_target install -D -m 0755 "$ACC_RUST_TOOLS_DIR/target/release/libacc_tools.so" "$1/libacc_tools.so" || return 1
  printf '0\n' >&2
}

# acc_install_tracker_tools - Install the required library and native programs before replacing scripts.
# Parameters: $1 - directory that holds codex-agent-tracker.
# Returns: 0 when every program is usable, 1 otherwise.
acc_install_tracker_tools() {
  printf 'directory=%s\n' "$1" >&2
  local binary status=0
  local -a tools=(
    acc-agent-run acc-antigravity-hook acc-codex-login acc-queue-worker
    acc-rate-limit-worker acc-github-activity acc-opencode-free acc-focus-window
    acc-outline-helper acc-workspace-placement acc-harness-rates acc-tracker
    acc-limited-windows acc-vibe-usage acc-vibe-hook acc-window-icons
  )
  if acc_build_rust_tool libacc_tools.so "${tools[@]}"; then
    tools=(libacc_tools.so "${tools[@]}")
    run_as_target install -D -m 0755 -t "$1" "${tools[@]/#/"$ACC_RUST_TOOLS_DIR/target/release/"}" || status=1
  else
    acc_install_tracker_library "$1" || return 1
    # Cargo may have left stale outputs. Only a successful individual build
    # can replace a working tool when another target broke the batch.
    msg "WARN: Tracker build failed. Checking each tool separately."
    for binary in "${tools[@]}"; do
      acc_install_rust_tool "$binary" "$1/$binary" || status=1
    done
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}
