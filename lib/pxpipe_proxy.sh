#!/usr/bin/env bash
# Install and provision the optional pxpipe proxy used by Claude Code launches.
#
# Install source is the public npm package `pxpipe-proxy` (teamchong/pxpipe)
# into an isolated user-owned prefix. As of 0.11.x the registry package includes
# `claude-opus-5` in its default model scope (alongside claude-fable-5).

PXPIPE_NPM_PREFIX="${PXPIPE_NPM_PREFIX:-$TARGET_HOME/.local/pxpipe-proxy}"
PXPIPE_SERVICE_NAME="${PXPIPE_SERVICE_NAME:-pxpipe-proxy.service}"
# Public registry package, pinned to an immutable version: pxpipe-proxy@0.9.0
# (published 2026-07-14). Never leave this unpinned — `npm install -g pxpipe-proxy`
# tracks whatever `latest` points at, so a renamed or compromised publish would
# be installed. The pin is a plain constant: an empty PXPIPE_NPM_PACKAGE falls
# back to the pin, and any set value that is not exactly the pin is rejected
# fail closed in _pxpipe_require_pinned_package, so an env override can never
# swap the installed spec for an unhashed one.
PXPIPE_NPM_PACKAGE_PIN="pxpipe-proxy@0.9.0"
PXPIPE_NPM_PACKAGE="${PXPIPE_NPM_PACKAGE:-$PXPIPE_NPM_PACKAGE_PIN}"

# _pxpipe_require_pinned_package — fail closed when the resolved npm package
# spec is empty or differs from the pinned spec, so a set-value env override
# can never install anything but the pin.
#
# Parameters: none (uses PXPIPE_NPM_PACKAGE, PXPIPE_NPM_PACKAGE_PIN).
# Returns: 0 when PXPIPE_NPM_PACKAGE equals the pin, 1 (with a message) otherwise.
_pxpipe_require_pinned_package() {
  if [ -z "$PXPIPE_NPM_PACKAGE" ]; then
    msg "pxpipe: PXPIPE_NPM_PACKAGE is empty; refusing to install an unpinned pxpipe-proxy" >&2
    return 1
  fi
  if [ "$PXPIPE_NPM_PACKAGE" != "$PXPIPE_NPM_PACKAGE_PIN" ]; then
    msg "pxpipe: PXPIPE_NPM_PACKAGE='$PXPIPE_NPM_PACKAGE' is not the pinned spec '$PXPIPE_NPM_PACKAGE_PIN'; refusing to install an overridden package spec" >&2
    return 1
  fi
  return 0
}

# configure_pxpipe_proxy_runtime installs the side-effect-free detector/launcher
# and user service. When a Node package is already present—including a manual
# npx cache install—it enables and starts the service for current and future
# Linux sessions. Without a package the unit remains safely dormant.
#
# Parameters: none (uses TARGET_HOME, SCRIPT_DIR, PXPIPE_NPM_PREFIX,
# PXPIPE_SERVICE_NAME).
configure_pxpipe_proxy_runtime() {
  local bin_dir="$TARGET_HOME/.local/bin"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  local helper="$bin_dir/acc-pxpipe-proxy"
  local service_file="$systemd_dir/$PXPIPE_SERVICE_NAME"

  msg "Configuring pxpipe-proxy runtime helper and user unit under $TARGET_HOME"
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
    msg "pxpipe-proxy package detected; enabling user unit $PXPIPE_SERVICE_NAME"
    if ! declare -F user_unit_is_current >/dev/null || ! user_unit_is_current "$PXPIPE_SERVICE_NAME" --now; then
      run_as_target systemctl --user enable --now "$PXPIPE_SERVICE_NAME"
    fi
  else
    msg "pxpipe-proxy package not detected; leaving $PXPIPE_SERVICE_NAME dormant"
  fi
}

# install_pxpipe_proxy installs the public npm package into an isolated
# user-owned npm prefix and starts the service. Detection still accepts ACC
# prefix, global, or npx-cache installs; uninstall only removes the ACC prefix.
# Fails closed before npm runs when PXPIPE_NPM_PACKAGE is set to anything but
# the pinned spec.
#
# Parameters: none (uses PXPIPE_NPM_PREFIX, PXPIPE_NPM_PACKAGE,
# PXPIPE_SERVICE_NAME, and the installer run_as_target/need_cmd/msg helpers).
install_pxpipe_proxy() {
  need_cmd npm
  _pxpipe_require_pinned_package || return 1
  msg "Installing public npm package $PXPIPE_NPM_PACKAGE for Claude Code into $PXPIPE_NPM_PREFIX"
  run_as_target mkdir -p "$PXPIPE_NPM_PREFIX"
  msg "npm install -g --prefix $PXPIPE_NPM_PREFIX $PXPIPE_NPM_PACKAGE"
  run_as_target timeout 900 npm install -g --prefix "$PXPIPE_NPM_PREFIX" "$PXPIPE_NPM_PACKAGE" </dev/null 1>&2
  configure_pxpipe_proxy_runtime
  run_as_target systemctl --user restart "$PXPIPE_SERVICE_NAME"
  msg "pxpipe-proxy install finished; service $PXPIPE_SERVICE_NAME restarted"
}

# detect_pxpipe_proxy reports installed for ACC-owned, global, or npx-cached
# Node packages. The helper's detection mode never downloads the package.
#
# Parameters: none (uses TARGET_HOME, SCRIPT_DIR, PXPIPE_NPM_PREFIX).
detect_pxpipe_proxy() {
  HOME="$TARGET_HOME" ACC_PXPIPE_NPM_PREFIX="$PXPIPE_NPM_PREFIX" \
    bash "$SCRIPT_DIR/scripts/acc-pxpipe-proxy" --detect
}

# uninstall_pxpipe_proxy removes only ACC's isolated package. Manual global or
# npx-cache installs remain user-owned and continue to be detected.
#
# Parameters: none (uses PXPIPE_NPM_PREFIX, PXPIPE_SERVICE_NAME, PXPIPE_NPM_PACKAGE).
uninstall_pxpipe_proxy() {
  msg "Uninstalling ACC-owned pxpipe-proxy under $PXPIPE_NPM_PREFIX (global/npx installs left alone)"
  run_as_target systemctl --user disable --now "$PXPIPE_SERVICE_NAME" >/dev/null 2>&1 || true
  if [ -f "$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy/package.json" ]; then
    run_as_target npm uninstall -g --prefix "$PXPIPE_NPM_PREFIX" pxpipe-proxy </dev/null 1>&2 || true
  fi
  _isc_clear_receipt "pxpipe_proxy" || true
  msg "pxpipe-proxy uninstall finished"
}
