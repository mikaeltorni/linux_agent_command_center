#!/usr/bin/env python3
"""Tests for the Agent Command Center graphify installer helper (lib/graphify.sh).

Components:
  - test_graphify_package_defaults_to_pinned_version(): GRAPHIFY_PACKAGE falls
    back to the exact PyPI pin graphifyy==0.9.124 when unset.
  - test_graphify_install_uses_pin_without_upgrade_by_default(): the uv tool
    install command carries the pinned requirement and no --upgrade flag.
  - test_graphify_install_upgrade_only_with_explicit_opt_in(): --upgrade is
    passed only when GRAPHIFY_UPGRADE=1.
  - test_graphify_empty_package_fails_closed(): an explicitly empty
    GRAPHIFY_PACKAGE aborts the install before uv runs.
  - test_graphify_uninstall_uses_bare_package_name(): uv tool uninstall gets
    the distribution name with the version spec stripped.

Usage:
  python3 tests/test_graphify_lib.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
GRAPHIFY_LIB = ROOT_DIR / "lib" / "graphify.sh"


def _run_graphify_script(script_lines: list[str], extra_env: dict[str, str] | None = None):
    """Run a bash snippet that sources lib/graphify.sh with stubbed helpers.

    Parameters:
      script_lines: bash lines appended after the lib source + stubs.
      extra_env: extra environment variables for the subprocess.
    Returns:
      The completed subprocess (returncode, stdout, stderr).
    """
    lines = [
        "set -uo pipefail",
        "unset GRAPHIFY_PACKAGE GRAPHIFY_UPGRADE GRAPHIFY_BIN_NAME",
        f"source {str(GRAPHIFY_LIB)!r}",
        'msg() { printf \'%s\\n\' "$*" >&2; }',
        'run_as_target() { printf \'%s\\n\' "$*" >> "$GRAPHIFY_TEST_LOG"; return 0; }',
        '_isc_clear_receipt() { return 0; }',
        f"TARGET_HOME={tempfile.mkdtemp()!r}",
        "TARGET_USER=testuser",
        'GRAPHIFY_TEST_LOG="$TARGET_HOME/calls.log"',
        *script_lines,
    ]
    import os

    env = dict(os.environ)
    env.pop("GRAPHIFY_PACKAGE", None)
    env.pop("GRAPHIFY_UPGRADE", None)
    env.update(extra_env or {})
    return subprocess.run(
        ["bash", "-c", "\n".join(lines)],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def test_graphify_package_defaults_to_pinned_version():
    """Unset GRAPHIFY_PACKAGE must resolve to the exact pin graphifyy==0.9.124."""
    proc = _run_graphify_script(['printf \'PKG=%s\\n\' "$GRAPHIFY_PACKAGE"'])
    assert proc.returncode == 0, proc.stderr
    assert "PKG=graphifyy==0.9.124" in proc.stdout


def test_graphify_install_uses_pin_without_upgrade_by_default():
    """Default install runs `uv tool install graphifyy==0.9.124` with no --upgrade."""
    proc = _run_graphify_script(
        [
            "install_graphify_cli || { echo INSTALL-FAILED; exit 1; }",
            'grep -F "uv tool install graphifyy==0.9.124" "$GRAPHIFY_TEST_LOG" >/dev/null',
            'if grep -q -- "--upgrade" "$GRAPHIFY_TEST_LOG"; then echo UNEXPECTED-UPGRADE; exit 1; fi',
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_graphify_install_upgrade_only_with_explicit_opt_in():
    """GRAPHIFY_UPGRADE=1 is the only way --upgrade reaches uv tool install."""
    proc = _run_graphify_script(
        [
            "export GRAPHIFY_UPGRADE=1",
            "install_graphify_cli || { echo INSTALL-FAILED; exit 1; }",
            'grep -F -- "--upgrade" "$GRAPHIFY_TEST_LOG" >/dev/null',
            'grep -F "uv tool install --upgrade graphifyy==0.9.124" "$GRAPHIFY_TEST_LOG" >/dev/null',
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_graphify_empty_package_fails_closed():
    """An explicitly empty GRAPHIFY_PACKAGE must abort before uv is invoked."""
    proc = _run_graphify_script(
        [
            'export GRAPHIFY_PACKAGE=""',
            'if install_graphify_cli; then echo EMPTY-PIN-ACCEPTED; exit 1; fi',
            'if [ -e "$GRAPHIFY_TEST_LOG" ] && grep -q "uv tool install" "$GRAPHIFY_TEST_LOG"; then',
            '  echo "UV-RAN-DESPITE-EMPTY-PIN"; exit 1',
            "fi",
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "refusing to install an unpinned graphify" in proc.stderr


def test_graphify_uninstall_uses_bare_package_name():
    """uv tool uninstall receives graphifyy (the version spec stripped)."""
    proc = _run_graphify_script(
        [
            "uninstall_graphify",
            'grep -F "uv tool uninstall graphifyy" "$GRAPHIFY_TEST_LOG" >/dev/null',
            'if grep -q "graphifyy==" "$GRAPHIFY_TEST_LOG"; then echo SPEC-PASSED-TO-UNINSTALL; exit 1; fi',
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_graphify_exact_pin_set_value_is_accepted():
    """Setting GRAPHIFY_PACKAGE to exactly the pin installs the pin as usual."""
    proc = _run_graphify_script(
        [
            'export GRAPHIFY_PACKAGE="graphifyy==0.9.124"',
            "install_graphify_cli || { echo PIN-REJECTED; exit 1; }",
            'grep -F "uv tool install graphifyy==0.9.124" "$GRAPHIFY_TEST_LOG" >/dev/null',
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_graphify_different_version_override_fails_closed():
    """A set GRAPHIFY_PACKAGE with any other version aborts before uv runs."""
    proc = _run_graphify_script(
        [
            'export GRAPHIFY_PACKAGE="graphifyy==0.9.999"',
            'if install_graphify_cli; then echo VERSION-OVERRIDE-ACCEPTED; exit 1; fi',
            'if [ -e "$GRAPHIFY_TEST_LOG" ] && grep -q "uv tool install" "$GRAPHIFY_TEST_LOG"; then',
            '  echo "UV-RAN-DESPITE-VERSION-OVERRIDE"; exit 1',
            "fi",
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "not the pinned spec" in proc.stderr


def test_graphify_url_or_path_spec_override_fails_closed():
    """A URL/path package spec override is rejected, never passed to uv."""
    proc = _run_graphify_script(
        [
            'export GRAPHIFY_PACKAGE="graphifyy @ https://evil.example.com/pkg.tar.gz"',
            'if install_graphify_cli; then echo URL-SPEC-ACCEPTED; exit 1; fi',
            'if [ -e "$GRAPHIFY_TEST_LOG" ] && grep -q "uv tool install" "$GRAPHIFY_TEST_LOG"; then',
            '  echo "UV-RAN-DESPITE-URL-SPEC"; exit 1',
            "fi",
        ]
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "not the pinned spec" in proc.stderr


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL: {test_fn.__doc__} - {exc}")
    raise SystemExit(failed)
