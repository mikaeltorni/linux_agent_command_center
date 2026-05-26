#!/usr/bin/env python3
"""Tests for Agent Command Center Qwen/Codex install helper ownership.

Components:
  - test_qwen_codex_lib_exists_with_expected_functions(): Verifies the moved
    helper library defines the installer functions consumed by installation_scripts.
  - test_qwen_terminal_lib_moved_with_qwen_codex(): Verifies terminal helper
    functions moved with the Qwen/Codex installer helper.
  - test_no_stale_agent_scripts_dir_fallback(): Verifies the moved library uses
    its own repository paths rather than installation_scripts-era fallbacks.

Usage:
  python3 tests/test_qwen_codex_lib.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
QWEN_CODEX_LIB = ROOT_DIR / "lib" / "qwen_codex.sh"
QWEN_TERMINAL_LIB = ROOT_DIR / "lib" / "qwen_terminal.sh"


def test_qwen_codex_lib_exists_with_expected_functions():
    """Moved qwen_codex.sh should define all installer-facing helper functions."""
    assert QWEN_CODEX_LIB.is_file()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(QWEN_CODEX_LIB)!r}",
                    "declare -F install_qwen_codex_cli install_codex_notify_hook regenerate_qwen_config_toml regenerate_qwen_model_catalog >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_qwen_terminal_lib_moved_with_qwen_codex():
    """Moved qwen_terminal.sh should keep terminal helper functions in Agent Command Center."""
    assert QWEN_TERMINAL_LIB.is_file()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(QWEN_TERMINAL_LIB)!r}",
                    "declare -F reset_qwen_terminal_modes drain_qwen_terminal_input restore_qwen_terminal sanitize_qwen_followup read_qwen_followup >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_no_stale_agent_scripts_dir_fallback():
    """Moved qwen_codex.sh should not depend on the old AGENT_SCRIPTS_DIR fallback."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")
    assert "AGENT_SCRIPTS_DIR" not in source
    assert "agent_command_center_" not in source
    assert "ACC_DIR" in source
    assert 'source "$ACC_LIB_DIR/qwen_terminal.sh"' in source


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
