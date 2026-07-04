#!/usr/bin/env bash
# Install and provision the optional pxpipe proxy used by Claude Code launches.

PXPIPE_NPM_PREFIX="${PXPIPE_NPM_PREFIX:-$TARGET_HOME/.local/pxpipe-proxy}"
PXPIPE_SERVICE_NAME="${PXPIPE_SERVICE_NAME:-pxpipe-proxy.service}"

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

# install_pxpipe_proxy installs pxpipe in an isolated user-owned npm prefix and
# starts the service. It does not alter the machine-wide npm prefix.
install_pxpipe_proxy() {
  need_cmd npm
  msg "Installing pxpipe-proxy for Claude Code (significantly reduces Fable 5 usage)"
  run_as_target mkdir -p "$PXPIPE_NPM_PREFIX"
  run_as_target timeout 900 npm install -g --prefix "$PXPIPE_NPM_PREFIX" pxpipe-proxy </dev/null 1>&2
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
