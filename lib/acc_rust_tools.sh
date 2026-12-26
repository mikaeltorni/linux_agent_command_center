#!/usr/bin/env bash
# acc_rust_tools.sh - Build and install the native ACC tools.
#
# Components:
#   - acc_ensure_cargo(): find the user's cargo, or install the pinned toolchain.
#   - acc_build_rust_tool(): build one binary for the installer itself.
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

# acc_build_rust_tool - Build one native tool for use from the checkout.
# Parameters: $1 - binary name, or libacc_tools.so for the shared library.
# Returns: 0 when target/release holds a current binary, 1 otherwise.
acc_build_rust_tool() {
  printf 'binary=%s\n' "$1" >&2
  local binary="$1" cargo
  local -a product=(--bin "$1")
  [[ "$binary" != lib*.so ]] || product=(--lib)
  cargo="$(acc_ensure_cargo)" || return 1
  run_as_target env PATH="$(dirname "$cargo"):$PATH" "$cargo" build \
    --quiet --release --locked --manifest-path "$ACC_RUST_TOOLS_DIR/Cargo.toml" \
    --target-dir "$ACC_RUST_TOOLS_DIR/target" "${product[@]}" >&2 || return 1
  printf '0\n' >&2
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

# acc_install_tracker_tools - Install the native programs the tracker runs.
# Parameters: $1 - directory that holds codex-agent-tracker.
# Returns: 0 when every program is usable, 1 otherwise.
acc_install_tracker_tools() {
  printf 'directory=%s\n' "$1" >&2
  acc_install_rust_tool acc-agent-run "$1/acc-agent-run" || return 1
  acc_install_rust_tool acc-antigravity-hook "$1/acc-antigravity-hook" || return 1
  acc_install_rust_tool acc-codex-login "$1/acc-codex-login" || return 1
  acc_install_rust_tool acc-queue-worker "$1/acc-queue-worker" || return 1
  acc_install_rust_tool acc-rate-limit-worker "$1/acc-rate-limit-worker" || return 1
  acc_install_rust_tool acc-github-activity "$1/acc-github-activity" || return 1
  acc_install_rust_tool acc-opencode-free "$1/acc-opencode-free" || return 1
  acc_install_rust_tool acc-focus-window "$1/acc-focus-window" || return 1
  acc_install_rust_tool acc-outline-helper "$1/acc-outline-helper" || return 1
  acc_install_rust_tool acc-workspace-placement "$1/acc-workspace-placement" || return 1
  acc_install_rust_tool acc-harness-rates "$1/acc-harness-rates" || return 1
  acc_install_rust_tool acc-tracker "$1/acc-tracker" || return 1
  acc_install_rust_tool acc-limited-windows "$1/acc-limited-windows" || return 1
  acc_install_rust_tool acc-vibe-usage "$1/acc-vibe-usage" || return 1
  acc_install_rust_tool acc-vibe-hook "$1/acc-vibe-hook" || return 1
  acc_install_rust_tool acc-window-icons "$1/acc-window-icons" || return 1
  printf '0\n' >&2
}
