#!/usr/bin/env python3
"""Focused tests for pxpipe-proxy install, detection, and runtime provisioning."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "scripts" / "acc-pxpipe-proxy"
PXPIPE_LIB = ROOT / "lib" / "pxpipe_proxy.sh"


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
msg() { printf '%s\n' "$*" >&2; }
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
msg() { printf '%s\n' "$*" >&2; }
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


def test_install_source_is_public_registry_only() -> None:
    """Installer must install the public npm package, not a personal fork checkout."""
    source = PXPIPE_LIB.read_text(encoding="utf-8")
    assert "mikaeltorni/pxpipe" not in source
    assert "PXPIPE_GIT_URL" not in source
    assert "PXPIPE_SOURCE" not in source
    assert "projects/pxpipe" not in source
    assert "npm install -g --prefix" in source
    # Registry package name appears as the install target (not only in comments).
    assert "pxpipe-proxy" in source
    # The package spec must be pinned to an immutable version, not left unpinned.
    assert 'PXPIPE_NPM_PACKAGE_PIN="pxpipe-proxy@0.9.0"' in source
    assert 'PXPIPE_NPM_PACKAGE="${PXPIPE_NPM_PACKAGE:-$PXPIPE_NPM_PACKAGE_PIN}"' in source
    assert "_pxpipe_require_pinned_package" in source
    assert "Keep unpinned" not in source
    # No clone/build helpers for a git/local tree.
    assert "_pxpipe_prepare_source" not in source
    assert "_pxpipe_ensure_built" not in source
    assert "git clone" not in source


def test_install_pxpipe_proxy_invokes_public_npm_package(tmp_path: Path) -> None:
    """install_pxpipe_proxy must npm-install the public registry package name."""
    home = tmp_path / "home"
    calls = tmp_path / "npm-calls"
    script = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
CALLS="$3"
PXPIPE_NPM_PREFIX="$TARGET_HOME/.local/pxpipe-proxy"
need_cmd() { :; }
msg() { printf '%s\n' "$*" >&2; }
run_as_target() {
  if [ "$1" = timeout ]; then
    # timeout N npm install -g --prefix PREFIX SPEC...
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
        ["bash", "-c", script, "_", str(home), str(ROOT), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    npm_lines = calls.read_text(encoding="utf-8").splitlines()
    assert npm_lines, "expected npm install to be invoked"
    joined = "\n".join(npm_lines)
    # Must install the public package name via registry, not a local path or GitHub URL.
    assert "npm install -g --prefix" in joined
    assert any(line.rstrip().endswith(" pxpipe-proxy@0.9.0") for line in npm_lines), (
        f"expected trailing pinned package spec pxpipe-proxy@0.9.0 in npm lines, got: {npm_lines!r}"
    )
    assert "mikaeltorni" not in joined
    assert "github.com" not in joined
    assert "--install-links" not in joined
    # Install target (final npm arg) must be the pinned package spec, not a path/URL.
    for line in npm_lines:
        if "npm install" in line:
            tokens = line.split()
            assert tokens[-1] == "pxpipe-proxy@0.9.0"
            assert not tokens[-1].startswith("/")
            assert "://" not in tokens[-1]


def test_pxpipe_exact_pin_set_value_is_accepted(tmp_path: Path) -> None:
    """Setting PXPIPE_NPM_PACKAGE to exactly the pin installs the pin as usual."""
    home = tmp_path / "home"
    calls = tmp_path / "npm-calls"
    script = r'''
set -uo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
CALLS="$3"
PXPIPE_NPM_PREFIX="$TARGET_HOME/.local/pxpipe-proxy"
need_cmd() { :; }
msg() { printf '%s\n' "$*" >&2; }
run_as_target() {
  if [ "$1" = timeout ]; then
    shift 2
    printf '%s\n' "$*" >>"$CALLS"
    mkdir -p "$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy"
    printf '%s\n' '{"name":"pxpipe-proxy"}' >"$PXPIPE_NPM_PREFIX/lib/node_modules/pxpipe-proxy/package.json"
    return 0
  fi
  if [ "$1" = systemctl ]; then return 0; fi
  "$@"
}
reload_systemd_daemon() { :; }
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
PXPIPE_NPM_PACKAGE="pxpipe-proxy@0.9.0"
install_pxpipe_proxy || { echo PIN-REJECTED; exit 1; }
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    npm_lines = calls.read_text(encoding="utf-8").splitlines()
    assert any(line.rstrip().endswith(" pxpipe-proxy@0.9.0") for line in npm_lines), npm_lines


def test_pxpipe_overridden_package_fails_closed(tmp_path: Path) -> None:
    """A set PXPIPE_NPM_PACKAGE that is not the pin aborts before npm runs."""
    home = tmp_path / "home"
    calls = tmp_path / "npm-calls"
    script = r'''
set -uo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
CALLS="$3"
PXPIPE_NPM_PREFIX="$TARGET_HOME/.local/pxpipe-proxy"
need_cmd() { :; }
msg() { printf '%s\n' "$*" >&2; }
run_as_target() {
  if [ "$1" = timeout ] || [ "$1" = npm ]; then
    printf '%s\n' "$*" >>"$CALLS"
    return 0
  fi
  if [ "$1" = systemctl ]; then return 0; fi
  "$@"
}
reload_systemd_daemon() { :; }
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
PXPIPE_NPM_PACKAGE="pxpipe-proxy@0.9.1"
if install_pxpipe_proxy; then echo VERSION-OVERRIDE-ACCEPTED; exit 1; fi
PXPIPE_NPM_PACKAGE="https://evil.example.com/pkg.tgz"
if install_pxpipe_proxy; then echo URL-SPEC-ACCEPTED; exit 1; fi
if [ -e "$CALLS" ] && grep -q "npm install" "$CALLS"; then
  echo "NPM-RAN-DESPITE-OVERRIDE"; exit 1
fi
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert "not the pinned spec" in result.stderr


def test_uninstall_only_clears_acc_prefix(tmp_path: Path) -> None:
    """uninstall_pxpipe_proxy should npm-uninstall only under the ACC prefix."""
    home = tmp_path / "home"
    prefix = home / ".local" / "pxpipe-proxy"
    package = prefix / "lib/node_modules/pxpipe-proxy/package.json"
    package.parent.mkdir(parents=True)
    package.write_text('{"name":"pxpipe-proxy"}\n', encoding="utf-8")
    calls = tmp_path / "npm-calls"
    script = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
CALLS="$3"
PXPIPE_NPM_PREFIX="$TARGET_HOME/.local/pxpipe-proxy"
_isc_clear_receipt() { :; }
msg() { printf '%s\n' "$*" >&2; }
run_as_target() {
  if [ "$1" = npm ]; then
    printf '%s\n' "$*" >>"$CALLS"
    return 0
  fi
  if [ "$1" = systemctl ]; then
    return 0
  fi
  "$@"
}
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
uninstall_pxpipe_proxy
'''

    result = subprocess.run(
        ["bash", "-c", script, "_", str(home), str(ROOT), str(calls)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    npm_lines = calls.read_text(encoding="utf-8").splitlines()
    assert npm_lines
    joined = "\n".join(npm_lines)
    assert "npm uninstall -g --prefix" in joined
    assert str(prefix) in joined
    assert joined.rstrip().endswith("pxpipe-proxy")
