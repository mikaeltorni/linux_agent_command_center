#!/usr/bin/env bash
# Install and provision the optional pxpipe proxy used by Claude Code launches.
#
# Install source is the mikaeltorni/pxpipe fork (local ~/projects/pxpipe checkout
# preferred), not the public npm registry package alone — the fork carries Opus 5
# model support that the published registry tarball may lack.

PXPIPE_NPM_PREFIX="${PXPIPE_NPM_PREFIX:-$TARGET_HOME/.local/pxpipe-proxy}"
PXPIPE_SERVICE_NAME="${PXPIPE_SERVICE_NAME:-pxpipe-proxy.service}"
# Local fork checkout (preferred). Override with PXPIPE_SOURCE for worktrees/tests.
PXPIPE_SOURCE="${PXPIPE_SOURCE:-$TARGET_HOME/projects/pxpipe}"
# Git URL of the fork when the local checkout is missing.
PXPIPE_GIT_URL="${PXPIPE_GIT_URL:-https://github.com/mikaeltorni/pxpipe.git}"

# _pxpipe_dist_ready SOURCE_DIR — true when a built package tree is present.
#
# Parameters:
#   SOURCE_DIR — absolute path to a pxpipe checkout with package.json.
_pxpipe_dist_ready() {
  local source_dir="$1"
  [ -d "$source_dir/dist" ] || return 1
  [ -f "$source_dir/dist/node.js" ] || [ -f "$source_dir/dist/core/index.js" ]
}

# _pxpipe_ensure_built SOURCE_DIR — build dist/ when missing so npm install of a
# git tree (dist is gitignored) still yields a runnable package.
#
# Parameters:
#   SOURCE_DIR — absolute path to a pxpipe checkout with package.json.
_pxpipe_ensure_built() {
  local source_dir="$1"
  if _pxpipe_dist_ready "$source_dir"; then
    msg "pxpipe dist/ already present under $source_dir"
    return 0
  fi
  msg "Building pxpipe at $source_dir (dist/ missing; required for npm install from git/local tree)"
  if command -v pnpm >/dev/null 2>&1; then
    run_as_target bash -lc "cd $(printf '%q' "$source_dir") && pnpm install && pnpm run build" </dev/null 1>&2
  else
    run_as_target bash -lc "cd $(printf '%q' "$source_dir") && npm install && npm run build" </dev/null 1>&2
  fi
  if ! _pxpipe_dist_ready "$source_dir"; then
    echo "error: pxpipe build did not produce dist/ under $source_dir" >&2
    return 1
  fi
}

# _pxpipe_prepare_source — ensure PXPIPE_SOURCE exists (clone fork if needed) and
# is built. Sets global _PXPIPE_INSTALL_SPEC to the local path for npm install.
#
# Uses a side-effect variable rather than command substitution so installer msg()
# output (stdout) is not mixed into the install path.
_pxpipe_prepare_source() {
  local source_dir="$PXPIPE_SOURCE"
  _PXPIPE_INSTALL_SPEC=""
  if [ -f "$source_dir/package.json" ]; then
    msg "Using local pxpipe fork checkout: $source_dir"
  else
    msg "Local pxpipe checkout missing at $source_dir; cloning $PXPIPE_GIT_URL"
    run_as_target mkdir -p "$(dirname -- "$source_dir")"
    if [ ! -d "$source_dir/.git" ]; then
      run_as_target git clone "$PXPIPE_GIT_URL" "$source_dir" </dev/null 1>&2
    fi
    if [ ! -f "$source_dir/package.json" ]; then
      echo "error: failed to obtain pxpipe fork at $source_dir from $PXPIPE_GIT_URL" >&2
      return 1
    fi
  fi
  _pxpipe_ensure_built "$source_dir" || return 1
  _PXPIPE_INSTALL_SPEC="$source_dir"
}

# configure_pxpipe_proxy_runtime installs the side-effect-free detector/launcher
# and user service. When a Node package is already present—including a manual
# npx cache install—it enables and starts the service for current and future
# Linux sessions. Without a package the unit remains safely dormant.
configure_pxpipe_proxy_runtime() {
  local bin_dir="$TARGET_HOME/.local/bin"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local helper="$bin_dir/acc-pxpipe-proxy"
  local service_file="$systemd_dir/$PXPIPE_SERVICE_NAME"

  run_as_target mkdir -p "$bin_dir" "$systemd_dir"
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/acc-pxpipe-proxy" "$helper"
  run_as_target tee "$service_file" >/dev/null <<EOF
[Unit]
Description=pxpipe token-saving proxy for Claude Code
After=network-online.target

[Service]
Type=simple
Environment=ACC_PXPIPE_NPM_PREFIX=${PXPIPE_NPM_PREFIX}
ExecStart=${helper} --serve
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF
  reload_systemd_daemon
  if run_as_target env HOME="$TARGET_HOME" ACC_PXPIPE_NPM_PREFIX="$PXPIPE_NPM_PREFIX" \
      "$helper" --detect; then
    run_as_target systemctl --user enable --now "$PXPIPE_SERVICE_NAME"
  fi
}

# install_pxpipe_proxy installs the mikaeltorni/pxpipe fork into an isolated
# user-owned npm prefix and starts the service. Prefers a local
# ~/projects/pxpipe checkout (builds dist/ when needed); clones the fork when
# that path is missing. Does not install the bare public registry package name.
install_pxpipe_proxy() {
  need_cmd npm
  need_cmd git
  msg "Installing pxpipe-proxy from mikaeltorni/pxpipe fork for Claude Code"
  run_as_target mkdir -p "$PXPIPE_NPM_PREFIX"
  _pxpipe_prepare_source || return 1
  msg "npm install -g --prefix $PXPIPE_NPM_PREFIX --install-links from $_PXPIPE_INSTALL_SPEC"
  # --install-links copies the local tree into the prefix instead of symlinking
  # the checkout (so removing a worktree cannot break the running service).
  run_as_target timeout 900 npm install -g --prefix "$PXPIPE_NPM_PREFIX" --install-links "$_PXPIPE_INSTALL_SPEC" </dev/null 1>&2
  configure_pxpipe_proxy_runtime
  run_as_target systemctl --user restart "$PXPIPE_SERVICE_NAME"
}

# detect_pxpipe_proxy reports installed for ACC-owned, global, or npx-cached
# Node packages. The helper's detection mode never downloads the package.
detect_pxpipe_proxy() {
  HOME="$TARGET_HOME" ACC_PXPIPE_NPM_PREFIX="$PXPIPE_NPM_PREFIX" \
    bash "$SCRIPT_DIR/scripts/acc-pxpipe-proxy" --detect
}

# uninstall_pxpipe_proxy removes only ACC's isolated package. Manual global or
# npx-cache installs remain user-owned and continue to be detected.
uninstall_pxpipe_proxy() {
  run_as_target systemctl --user disable --now "$PXPIPE_SERVICE_NAME" >/dev/null 2>&1 || true
  if [ -f "$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy/package.json" ]; then
    run_as_target npm uninstall -g --prefix "$PXPIPE_NPM_PREFIX" pxpipe-proxy </dev/null 1>&2 || true
  fi
  _isc_clear_receipt "pxpipe_proxy" || true
}
