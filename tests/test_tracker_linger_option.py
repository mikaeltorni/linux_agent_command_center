#!/usr/bin/env python3
"""Tests for the ACC_ENABLE_LINGER option around loginctl enable-linger.

Components:
  - test_linger_defaults_to_on(): unset/on values keep enabling linger.
  - test_linger_off_skips_with_log_line(): off skips loginctl and logs the skip.
  - test_linger_invalid_values_fail_closed(): bad values abort without enabling.
  - test_tracker_install_routes_linger_through_the_option(): installer calls the helper.

Usage:
  python3 -m pytest tests/test_tracker_linger_option.py
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_LIB = ROOT_DIR / "lib" / "codex_agent_tracker.sh"


def _extract_bash_function(source: str, name: str) -> str:
    """Return the text of a top-level bash function definition.

    Parameters: source - full script text; name - function defined as ``name() {`` at column 0.
    Returns: The function definition including its closing brace.
    """
    print(f"source_bytes={len(source)} name={name}")
    start = source.index(f"{name}() {{")
    end = source.index("\n}\n", start) + len("\n}\n")
    result = source[start:end]
    print(f"extracted_bytes={len(result)}")
    return result


def _run_linger_helper(value: str | None, tmp_path: Path) -> subprocess.CompletedProcess:
    """Run enable_target_user_linger in a stubbed bash harness.

    Parameters: value - ACC_ENABLE_LINGER setting (None leaves it unset); tmp_path - work dir for the call log.
    Returns: The completed subprocess with loginctl/msg stubbed.
    """
    print(f"value={value!r} tmp_path={tmp_path}")
    source = TRACKER_LIB.read_text(encoding="utf-8")
    helper = _extract_bash_function(source, "enable_target_user_linger")
    calls = tmp_path / "calls.log"
    script = f"""
set -euo pipefail
CALLS="{calls}"
msg() {{ printf 'MSG:%s\\n' "$*"; }}
loginctl() {{ printf 'loginctl %s\\n' "$*" >> "$CALLS"; }}
{helper}
rc=0
enable_target_user_linger test-user || rc=$?
printf 'RC=%s\\n' "$rc"
"""
    env = dict(os.environ)
    env.pop("ACC_ENABLE_LINGER", None)
    if value is not None:
        env["ACC_ENABLE_LINGER"] = value
    proc = subprocess.run(
        ["bash", "-c", script], env=env, text=True, capture_output=True, check=False
    )
    print(proc.returncode)
    print(proc.stdout)
    print(proc.stderr)
    return proc


@pytest.mark.parametrize("value", [None, "on", "ON", "On"])
def test_linger_defaults_to_on(value, tmp_path):
    """Unset or on (any case) keeps the current behavior: loginctl enable-linger runs.

    Parameters: value - ACC_ENABLE_LINGER setting; tmp_path - isolated log dir.
    Returns: None.
    """
    print(f"value={value!r} tmp_path={tmp_path}")
    proc = _run_linger_helper(value, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "RC=0" in proc.stdout
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert calls.strip() == "loginctl enable-linger test-user"
    assert "skipping" not in proc.stdout
    print(None)


@pytest.mark.parametrize("value", ["off", "OFF", "Off"])
def test_linger_off_skips_with_log_line(value, tmp_path):
    """off skips enable-linger, logs the skip line, and still succeeds.

    Parameters: value - ACC_ENABLE_LINGER setting; tmp_path - isolated log dir.
    Returns: None.
    """
    print(f"value={value!r} tmp_path={tmp_path}")
    proc = _run_linger_helper(value, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "RC=0" in proc.stdout
    log_path = tmp_path / "calls.log"
    assert not log_path.exists() or log_path.read_text(encoding="utf-8").strip() == ""
    skip_lines = [
        line
        for line in proc.stdout.splitlines()
        if line.startswith("MSG:") and "ACC_ENABLE_LINGER=off" in line and "skipping" in line
    ]
    assert skip_lines, proc.stdout
    print(None)


@pytest.mark.parametrize("value", ["bogus", "1", "yes", "enable", ""])
def test_linger_invalid_values_fail_closed(value, tmp_path):
    """Invalid values are rejected fail-closed: non-zero from the helper, loginctl never runs.

    Parameters: value - ACC_ENABLE_LINGER setting; tmp_path - isolated log dir.
    Returns: None.
    """
    print(f"value={value!r} tmp_path={tmp_path}")
    proc = _run_linger_helper(value, tmp_path)
    assert proc.returncode == 0, proc.stderr  # the harness survives the helper failure
    assert "RC=1" in proc.stdout
    log_path = tmp_path / "calls.log"
    assert not log_path.exists() or log_path.read_text(encoding="utf-8").strip() == ""
    assert "ACC_ENABLE_LINGER" in proc.stderr
    assert 'must be "on" or "off"' in proc.stderr
    print(None)


def test_tracker_install_routes_linger_through_the_option():
    """configure_codex_agent_tracker must call the option helper, never loginctl directly.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = TRACKER_LIB.read_text(encoding="utf-8")
    assert "enable_target_user_linger() {" in source
    # Span of configure_codex_agent_tracker up to the next top-level function.
    core_body = source.split("configure_codex_agent_tracker() {", 1)[1].split(
        "install_kitty_terminal_description_integration() {", 1
    )[0]
    assert 'enable_target_user_linger "$TARGET_USER" || return 1' in core_body
    assert "loginctl enable-linger" not in core_body
    # The only raw loginctl enable-linger call in the whole lib is inside the helper.
    helper = _extract_bash_function(source, "enable_target_user_linger")
    assert "loginctl enable-linger" in helper
    assert "loginctl enable-linger" not in source.replace(helper, "")
    print(None)
