#!/usr/bin/env python3
"""Focused tests for side-effect-free pxpipe Node-package detection."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "scripts" / "acc-pxpipe-proxy"


def _detect(home: Path, prefix: Path) -> subprocess.CompletedProcess[str]:
    """Run the helper's detection mode in an isolated fake home."""
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        ACC_PXPIPE_NPM_PREFIX=str(prefix),
        PATH="/usr/bin:/bin",
    )
    return subprocess.run(
        ["bash", str(HELPER), "--detect"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_detects_acc_owned_node_package(tmp_path: Path) -> None:
    """An isolated ACC npm-prefix install should mark the component installed."""
    prefix = tmp_path / "prefix"
    package = prefix / "lib/node_modules/pxpipe-proxy/package.json"
    package.parent.mkdir(parents=True)
    package.write_text('{"name":"pxpipe-proxy"}\n', encoding="utf-8")

    assert _detect(tmp_path / "home", prefix).returncode == 0


def test_detects_existing_npx_cache_package(tmp_path: Path) -> None:
    """A package fetched manually by npx should also mark the component installed."""
    home = tmp_path / "home"
    package = home / ".npm/_npx/cache-key/node_modules/pxpipe-proxy/package.json"
    package.parent.mkdir(parents=True)
    package.write_text('{"name":"pxpipe-proxy"}\n', encoding="utf-8")

    assert _detect(home, tmp_path / "prefix").returncode == 0


def test_absent_package_is_not_detected(tmp_path: Path) -> None:
    """Detection must not ask npx to download a missing package."""
    result = _detect(tmp_path / "home", tmp_path / "prefix")

    assert result.returncode != 0
    assert result.stdout == ""


def test_runtime_service_install_is_clean_home_idempotent(tmp_path: Path) -> None:
    """Provisioning the dormant detector/service twice should preserve output."""
    home = tmp_path / "home"
    script = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
run_as_target() { "$@"; }
reload_systemd_daemon() { :; }
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
configure_pxpipe_proxy_runtime
configure_pxpipe_proxy_runtime
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (home / ".local/bin/acc-pxpipe-proxy").read_bytes() == HELPER.read_bytes()
    unit = home / ".config/systemd/user/pxpipe-proxy.service"
    assert "ExecStart=" + str(home / ".local/bin/acc-pxpipe-proxy") in unit.read_text(
        encoding="utf-8"
    )


def test_detected_package_enables_service_for_linux_startup(tmp_path: Path) -> None:
    """A manual npx package should make runtime provisioning enable the unit."""
    home = tmp_path / "home"
    package = home / ".npm/_npx/cache-key/node_modules/pxpipe-proxy/package.json"
    package.parent.mkdir(parents=True)
    package.write_text('{"name":"pxpipe-proxy"}\n', encoding="utf-8")
    calls = tmp_path / "systemctl-calls"
    script = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
CALLS="$3"
run_as_target() {
  if [ "$1" = systemctl ]; then
    printf '%s\n' "$*" >>"$CALLS"
    return 0
  fi
  "$@"
}
reload_systemd_daemon() { :; }
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
configure_pxpipe_proxy_runtime
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "systemctl --user enable --now pxpipe-proxy.service"
    ]


def test_install_pxpipe_proxy_uses_fork_or_local_source() -> None:
    """Installer must install from the mikaeltorni fork / local checkout, not npm registry alone."""
    source = (ROOT / "lib" / "pxpipe_proxy.sh").read_text(encoding="utf-8")
    assert "mikaeltorni/pxpipe" in source or "projects/pxpipe" in source
    # Must not install the bare public registry package name alone as the only source.
    assert "npm install -g --prefix" in source
    # The install path must reference a local path or git URL, not only `pxpipe-proxy`.
    assert "PXPIPE_SOURCE" in source or "projects/pxpipe" in source
    assert "github.com/mikaeltorni/pxpipe" in source


def test_install_pxpipe_proxy_prefers_local_checkout(tmp_path: Path) -> None:
    """install_pxpipe_proxy should npm-install from a local built fork checkout."""
    home = tmp_path / "home"
    source = tmp_path / "pxpipe-src"
    dist_marker = source / "dist" / "core" / "index.js"
    dist_marker.parent.mkdir(parents=True)
    dist_marker.write_text("export {};\n", encoding="utf-8")
    (source / "package.json").write_text(
        '{"name":"pxpipe-proxy","version":"0.0.0-test"}\n', encoding="utf-8"
    )
    calls = tmp_path / "npm-calls"
    script = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
PXPIPE_SOURCE="$3"
CALLS="$4"
PXPIPE_NPM_PREFIX="$TARGET_HOME/.local/pxpipe-proxy"
need_cmd() { :; }
msg() { printf '%s\n' "$*" >&2; }
run_as_target() {
  if [ "$1" = timeout ]; then
    # timeout N npm install -g --prefix PREFIX --install-links SPEC
    shift 2
    printf '%s\n' "$*" >>"$CALLS"
    mkdir -p "$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy"
    printf '%s\n' '{"name":"pxpipe-proxy"}' >"$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy/package.json"
    return 0
  fi
  if [ "$1" = systemctl ]; then
    return 0
  fi
  "$@"
}
reload_systemd_daemon() { :; }
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
install_pxpipe_proxy
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT), str(source), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    npm_lines = calls.read_text(encoding="utf-8").splitlines()
    assert npm_lines, "expected npm install to be invoked"
    # Install target must be the local source path (not bare registry name)
    joined = "\n".join(npm_lines)
    assert str(source) in joined
    assert not any(line.rstrip().endswith(" pxpipe-proxy") for line in npm_lines)
