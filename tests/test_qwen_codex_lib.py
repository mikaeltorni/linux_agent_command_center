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
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
QWEN_CODEX_LIB = ROOT_DIR / "lib" / "qwen_codex.sh"
QWEN_TERMINAL_LIB = ROOT_DIR / "lib" / "qwen_terminal.sh"
CODEX_AGENT_TRACKER_LIB = ROOT_DIR / "lib" / "codex_agent_tracker.sh"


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
                    "declare -F install_qwen_codex_cli install_api_codex_cli install_codex_notify_hook regenerate_qwen_config_toml regenerate_qwen_model_catalog >/dev/null",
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


def test_qwen_config_uses_profile_file_layout():
    """write_qwen_config_toml should avoid legacy [profiles.qwen] in config.toml."""
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"dest={tmp!r}",
                        "toml_string_array() { local -n arr=$1; printf '['; local first=1 item; for item in \"${arr[@]}\"; do [ \"$first\" = 1 ] || printf ', '; first=0; printf '\"%s\"' \"$item\"; done; printf ']'; }",
                        "run_as_target() { \"$@\"; }",
                        "QWEN_CODEX_STATUS_LINE=(model current_dir)",
                        "QWEN_CODEX_LOCAL_PROVIDER=lmstudio",
                        "QWEN_CODEX_LMSTUDIO_MODEL=qwen/qwen3-coder-30b",
                        "QWEN_CODEX_CONTEXT_WINDOW=163840",
                        "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT=65536",
                        "QWEN_CODEX_REASONING_EFFORT=high",
                        "write_qwen_config_toml \"$dest\"",
                        "! grep -q '\\[profiles\\.qwen\\]' \"$dest/config.toml\"",
                        "test -f \"$dest/qwen.config.toml\"",
                        "grep -q 'model = \"qwen/qwen3-coder-30b\"' \"$dest/qwen.config.toml\"",
                        "grep -q 'multi_agent = false' \"$dest/qwen.config.toml\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_qwen_default_auto_compact_limit_tracks_long_context_window():
    """Local/Qwen defaults should not compact near a 32k-sized window."""
    defaults = (ROOT_DIR / "configs" / "lmstudio" / "defaults.sh").read_text(encoding="utf-8")

    assert 'QWEN_CODEX_CONTEXT_WINDOW="163840"' in defaults
    assert 'QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT="131072"' in defaults


def test_agent_command_helpers_compute_basename_at_runtime():
    """Generated ca/qa/qr/cr wrappers should pass the command name, not their full path."""
    source = CODEX_AGENT_TRACKER_LIB.read_text(encoding="utf-8")
    assert 'cmd="\\$(basename "\\$0")"' in source


def test_qr_helper_bypasses_prompt_to_open_picker_immediately():
    """Generated qr helper should let no-argument qr reach the resume picker directly."""
    source = CODEX_AGENT_TRACKER_LIB.read_text(encoding="utf-8")

    assert "cr|qr)" not in source
    assert "cr)" in source
    assert "qr prompt (or Enter for picker)" not in source


def test_base_qwen_wrapper_disables_lmstudio_incompatible_multi_agent_tool():
    """The base qwen wrapper should not send multi-agent custom tools to LM Studio."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")
    assert "--disable multi_agent" in source
    assert 'tracker="\\$HOME/.local/bin/codex-agent-tracker"' in source


def test_base_qwen_wrapper_restores_terminal_modes_after_codex_exit():
    """The base qwen wrapper should clear terminal modes before returning to the shell."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "$(declare -f reset_qwen_terminal_modes)" in source
    assert "$(declare -f drain_qwen_terminal_input)" in source
    assert "$(declare -f restore_qwen_terminal)" in source
    assert "restore_qwen_terminal_if_tty() {" in source
    assert 'restore_qwen_terminal_if_tty\nprompt_for_qwen_followup "\\$@"\nrestore_qwen_terminal_if_tty\nexit "\\$status"' in source


def test_qwen_followup_reader_is_time_limited():
    """read_qwen_followup should wait for the configured prompt timeout."""
    source = QWEN_TERMINAL_LIB.read_text(encoding="utf-8")

    assert 'deadline=$(( $(date +%s) + ${QWEN_CODEX_FOLLOWUP_TIMEOUT:-30} ))' in source
    assert 'stty -echo -icanon min 1 time 0' in source
    assert 'QWEN_CODEX_PASTE_CONTINUE_TIMEOUT' in source


def test_base_qwen_wrapper_prompts_for_queued_followup():
    """The base qwen wrapper should resume queued sessions from a follow-up prompt."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "$(declare -f sanitize_qwen_followup)" in source
    assert "$(declare -f consume_qwen_escape_sequence)" in source
    assert "$(declare -f append_qwen_followup_char)" in source
    assert "$(declare -f read_qwen_followup)" in source
    assert "prompt_for_qwen_followup() {" in source
    assert '[ -z "\\${CODEX_AGENT_QUEUE_ID:-}" ]' in source
    assert 'CODEX_AGENT_FOLLOWUP_CHAIN' in source
    assert '--followup-chain "\\${CODEX_AGENT_FOLLOWUP_CHAIN:-}"' in source
    assert 'latest-session-id --kind qwen --cwd "\\$PWD" --codex-home "\\$CODEX_HOME"' in source
    assert "qwen follow-up> " in source
    assert 'CODEX_AGENT_FOLLOWUP_CHAIN=1 CODEX_AGENT_QUEUE_ID= exec "\\$tracker" qr --session-id "\\$session_id" "\\$followup"' in source
    assert 'prompt_for_qwen_followup "\\$@"' in source


def test_numbered_qwen_wrapper_template_is_valid_bash():
    """Generated numbered qwen wrappers should pass bash syntax validation."""
    with tempfile.TemporaryDirectory() as tmp:
        wrapper_path = Path(tmp) / "qwen1"
        proc = subprocess.run(
            [
                "python3",
                "-c",
                "\n".join(
                    [
                        "from scripts.wrapper_template import generate_wrapper_body",
                        f"path = {str(wrapper_path)!r}",
                        "body = generate_wrapper_body(1, '/tmp/codex-home', '/tmp/npm', 'model/name', 'lmstudio', 'af_heart', 'high')",
                        "open(path, 'w', encoding='utf-8').write(body)",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "--disable multi_agent" in wrapper_path.read_text(encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-n", str(wrapper_path)],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr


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
