#!/usr/bin/env python3
"""Tests for Agent Command Center Qwen/Codex install helper ownership.

Components:
  - test_qwen_codex_lib_exists_with_expected_functions(): Verifies the moved
    helper library defines the installer functions consumed by installation_scripts.
  - test_qwen_terminal_lib_moved_with_qwen_codex(): Verifies terminal helper
    functions moved with the Qwen/Codex installer helper.
  - test_no_stale_agent_scripts_dir_fallback(): Verifies the moved library uses
    its own repository paths rather than installation_scripts-era fallbacks.
  - test_shared_codex_skills_have_agent_command_center_defaults(): Verifies
    shared skill defaults are owned by Agent Command Center.

Usage:
  python3 tests/test_qwen_codex_lib.py
"""

from __future__ import annotations

import os
import pty
import select
import signal
import subprocess
import tempfile
import time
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
                    "declare -F install_codex_cli install_qwen_codex_cli install_codex_notify_hook refresh_qwen_notify_hook regenerate_qwen_config_toml regenerate_qwen_model_catalog >/dev/null",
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


def test_shared_codex_skills_have_agent_command_center_defaults():
    """Shared Codex skill defaults should be owned by Agent Command Center."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "CODEX_SHARED_SKILLS=(" in source
    assert '"commit"' in source
    assert '"init-project"' in source
    assert '"linux-configuration"' in source
    assert '"programming-guidelines"' in source
    assert '"refactoring"' in source
    assert "install_shared_codex_skills() {" in source
    assert "codex_shared_skill_source() {" in source


def test_shared_skills_are_resolved_from_programming_prompts_repo():
    """Shared Codex skills should link from AGENTS_SKILLS_DIR into both Codex homes."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        skills_dir = root / "programming_prompts" / "skills"
        target_home = root / "home"
        for skill in (
            "commit",
            "init-project",
            "linux-configuration",
            "programming-guidelines",
            "refactoring",
        ):
            (skills_dir / skill).mkdir(parents=True)
            (skills_dir / skill / "SKILL.md").write_text(f"# {skill}\n", encoding="utf-8")

        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"TARGET_HOME={str(target_home)!r}",
                        "QWEN_CODEX_HOME=\"$TARGET_HOME/.codex-qwen\"",
                        f"AGENTS_SKILLS_DIR={str(skills_dir)!r}",
                        "msg() { :; }",
                        "run_as_target() { \"$@\"; }",
                        "install_shared_codex_skills",
                        "readlink \"$TARGET_HOME/.codex/skills/programming-guidelines\"",
                        "readlink \"$TARGET_HOME/.codex/skills/linux-configuration\"",
                        "readlink \"$TARGET_HOME/.codex-qwen/skills/init-project\"",
                        "readlink \"$TARGET_HOME/.codex-qwen/skills/refactoring\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )

    assert proc.returncode == 0, proc.stderr
    assert str(skills_dir) in proc.stdout


def test_shared_skill_resolves_from_plugin_tree():
    """The commit skill lives under plugins/*/skills in programming_prompts."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prompts_dir = root / "programming_prompts"
        commit_skill = prompts_dir / "plugins" / "commit-guidelines" / "skills" / "commit"
        commit_skill.mkdir(parents=True)
        (commit_skill / "SKILL.md").write_text("# commit\n", encoding="utf-8")

        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"PROGRAMMING_PROMPTS_DIR={str(prompts_dir)!r}",
                        "codex_shared_skill_source commit",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )

    assert proc.returncode == 0, proc.stderr
    assert str(commit_skill) in proc.stdout


def test_shared_desktop_and_init_skills_resolve_from_plugin_tree():
    """Plugin skills beyond commit should also deploy to Codex and Local homes."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prompts_dir = root / "programming_prompts"
        target_home = root / "home"
        plugin_skills = {
            "init-project": "init-project",
            "linux-desktop-configuration": "linux-configuration",
        }
        for plugin_name, skill_name in plugin_skills.items():
            skill_dir = prompts_dir / "plugins" / plugin_name / "skills" / skill_name
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(f"# {skill_name}\n", encoding="utf-8")

        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"TARGET_HOME={str(target_home)!r}",
                        "QWEN_CODEX_HOME=\"$TARGET_HOME/.codex-qwen\"",
                        f"PROGRAMMING_PROMPTS_DIR={str(prompts_dir)!r}",
                        "CODEX_SHARED_SKILLS=(init-project linux-configuration)",
                        "msg() { :; }",
                        "run_as_target() { \"$@\"; }",
                        "install_shared_codex_skills",
                        "readlink \"$TARGET_HOME/.codex/skills/linux-configuration\"",
                        "readlink \"$TARGET_HOME/.codex-qwen/skills/init-project\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )

    assert proc.returncode == 0, proc.stderr
    assert "linux-desktop-configuration/skills/linux-configuration" in proc.stdout
    assert "init-project/skills/init-project" in proc.stdout


def test_missing_shared_skill_does_not_abort_install():
    """A missing optional skill should be skipped, not abort the whole installer."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        skills_dir = root / "programming_prompts" / "skills"
        target_home = root / "home"
        # Only provide 'refactoring'; 'commit' and 'programming_guidelines' are absent.
        (skills_dir / "refactoring").mkdir(parents=True)
        (skills_dir / "refactoring" / "SKILL.md").write_text("# refactoring\n", encoding="utf-8")

        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"TARGET_HOME={str(target_home)!r}",
                        "QWEN_CODEX_HOME=\"$TARGET_HOME/.codex-qwen\"",
                        f"AGENTS_SKILLS_DIR={str(skills_dir)!r}",
                        "msg() { :; }",
                        "run_as_target() { \"$@\"; }",
                        "install_shared_codex_skills",
                        "readlink \"$TARGET_HOME/.codex/skills/refactoring\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )

    assert proc.returncode == 0, proc.stderr
    assert str(skills_dir / "refactoring") in proc.stdout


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
                        "grep -q 'apps = false' \"$dest/qwen.config.toml\"",
                        "grep -q 'enable_mcp_apps = false' \"$dest/qwen.config.toml\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_refresh_qwen_notify_hook_is_non_destructive():
    """refresh_qwen_notify_hook should update hook assets without reinstalling Local Codex."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "refresh_qwen_notify_hook() {" in source
    helper = source.split("refresh_qwen_notify_hook() {", 1)[1].split("# ── Config regeneration helpers", 1)[0]
    assert 'install -D -m 0755 "$notify_agent_source" "$QWEN_CODEX_HOME/notify_agent.py"' in helper
    assert 'write_qwen_config_toml "$QWEN_CODEX_HOME"' in helper
    # The refresh path regenerates the full wrapper from the current template
    # (which already exports CODEX_AGENT_RUN_ID) so shell-helper changes deploy
    # without the destructive reinstall that would wipe Local sessions.
    assert "write_qwen_wrapper" in helper
    assert "rm -rf" not in helper
    assert "npm install" not in helper


def test_qwen_default_auto_compact_limit_leaves_context_headroom():
    """Local/Qwen defaults should compact before exhausting the 32k window."""
    defaults = (ROOT_DIR / "configs" / "lmstudio" / "defaults.sh").read_text(encoding="utf-8")

    assert 'QWEN_CODEX_CONTEXT_WINDOW="131072"' in defaults
    assert 'QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT="114688"' in defaults
    assert "releases/download/model-files-v1.0/kokoro-v1.0.onnx" in defaults
    assert "releases/download/model-files-v1.0/voices-v1.0.bin" in defaults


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


def test_base_qwen_wrapper_disables_lmstudio_incompatible_custom_tools():
    """The base qwen wrapper should not send unsupported custom tools to LM Studio."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")
    assert "--disable multi_agent" in source
    assert "--disable apps" in source
    assert "--disable enable_mcp_apps" in source
    assert 'tracker="\\$HOME/.local/bin/codex-agent-tracker"' in source


def test_base_qwen_wrapper_preserves_selector_model_env():
    """The base qwen wrapper should keep model values set by nex/ornstein."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"TARGET_HOME={str(home)!r}",
                        "QWEN_CODEX_HOME=\"$TARGET_HOME/.codex-qwen\"",
                        "QWEN_CODEX_COMMAND=qwen",
                        "QWEN_CODEX_NPM_PREFIX=\"$TARGET_HOME/.local/codex-qwen\"",
                        "QWEN_CODEX_TTS_VOICE=af_heart",
                        "QWEN_CODEX_LMSTUDIO_MODEL=nex-n2-mini",
                        "QWEN_CODEX_LOCAL_PROVIDER=lmstudio",
                        "QWEN_CODEX_REASONING_EFFORT=high",
                        "LMSTUDIO_USER_SERVICE_NAME=lmstudio-serve.service",
                        "msg() { :; }",
                        "run_as_target() { \"$@\"; }",
                        "mkdir -p \"$TARGET_HOME/.local/bin\"",
                        "write_qwen_wrapper",
                        "grep -F 'export CODEX_AGENT_LMSTUDIO_MODEL=\"${CODEX_AGENT_LMSTUDIO_MODEL:-nex-n2-mini}\"' \"$TARGET_HOME/.local/bin/qwen\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_base_qwen_wrapper_uses_selector_model_only_for_queued_qa():
    """Selector model env should not force plain Local console launches."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -euo pipefail",
                        f"source {str(QWEN_CODEX_LIB)!r}",
                        f"TARGET_HOME={str(home)!r}",
                        "QWEN_CODEX_HOME=\"$TARGET_HOME/.codex-qwen\"",
                        "QWEN_CODEX_COMMAND=qwen",
                        "QWEN_CODEX_NPM_PREFIX=\"$TARGET_HOME/.local/codex-qwen\"",
                        "QWEN_CODEX_TTS_VOICE=af_heart",
                        "QWEN_CODEX_LMSTUDIO_MODEL=nex-n2-mini",
                        "QWEN_CODEX_LOCAL_PROVIDER=lmstudio",
                        "QWEN_CODEX_REASONING_EFFORT=high",
                        "LMSTUDIO_USER_SERVICE_NAME=lmstudio-serve.service",
                        "msg() { :; }",
                        "run_as_target() { \"$@\"; }",
                        "mkdir -p \"$TARGET_HOME/.local/bin\"",
                        "write_qwen_wrapper",
                        "wrapper=\"$TARGET_HOME/.local/bin/qwen\"",
                        "grep -F 'export CODEX_AGENT_QWEN_CONSOLE_MODEL=\"${CODEX_AGENT_QWEN_CONSOLE_MODEL:-nex-n2-mini}\"' \"$wrapper\"",
                        "grep -F 'qwen_model_arg=\"$CODEX_AGENT_QWEN_CONSOLE_MODEL\"' \"$wrapper\"",
                        "grep -F 'qwen_model_arg=\"$CODEX_AGENT_LMSTUDIO_MODEL\"' \"$wrapper\"",
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_base_qwen_wrapper_restores_terminal_modes_after_codex_exit():
    """The base qwen wrapper should clear terminal modes before returning to the shell."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "$(declare -f reset_qwen_terminal_modes)" in source
    assert "$(declare -f drain_qwen_terminal_input)" in source
    assert "$(declare -f restore_qwen_terminal)" in source
    assert "restore_qwen_terminal_if_tty() {" in source
    assert 'restore_qwen_terminal_if_tty\nif should_show_qwen_followup_after_status "\\$status"; then\n  prompt_for_qwen_followup "\\$@"\nfi\nrestore_qwen_terminal_if_tty\nexit "\\$status"' in source


def test_qwen_followup_reader_has_no_overall_deadline():
    """read_qwen_followup should have no overall deadline timeout."""
    source = QWEN_TERMINAL_LIB.read_text(encoding="utf-8")

    assert "python3" in source
    assert 'os.open("/dev/tty", os.O_RDWR)' in source
    assert "termios.tcsetattr" in source or "tty.setraw" in source
    assert "QWEN_CODEX_PASTE_CONTINUE_TIMEOUT" in source
    assert '"timeout"' not in source and "while IFS= read -r -s -N 1 ch <&3" not in source


def test_qwen_followup_reader_waits_for_tty_input():
    """The follow-up reader should remain blocked until a full line is entered."""
    command = "\n".join(
        [
            "set -euo pipefail",
            f"source {str(QWEN_TERMINAL_LIB)!r}",
            "printf 'READY\\n'",
            "if followup=\"$(read_qwen_followup)\"; then",
            "  printf 'FOLLOWUP=%s\\n' \"$followup\"",
            "else",
            "  printf 'FAILED\\n'",
            "fi",
        ]
    )
    pid, master_fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT_DIR)
        os.execvp("bash", ["bash", "-c", command])

    output = bytearray()

    def read_until(marker: bytes, timeout: float) -> bool:
        """Read terminal output until a marker appears or time expires."""
        deadline = time.monotonic() + timeout
        while marker not in output and time.monotonic() < deadline:
            readable, _, _ = select.select([master_fd], [], [], 0.05)
            if not readable:
                continue
            try:
                output.extend(os.read(master_fd, 4096))
            except OSError:
                break
        return marker in output

    try:
        assert read_until(b"READY", 2), bytes(output)
        time.sleep(0.2)
        exited_pid, _ = os.waitpid(pid, os.WNOHANG)
        assert exited_pid == 0, bytes(output)
        assert b"FAILED" not in output

        os.write(master_fd, b"write tests for installer_helpers.sh\n")
        assert read_until(b"FOLLOWUP=write tests for installer_helpers.sh", 2), bytes(output)
    finally:
        try:
            exited_pid, _ = os.waitpid(pid, os.WNOHANG)
            if exited_pid == 0:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        os.close(master_fd)




def test_qwen_followup_reader_moves_cursor_before_editing():
    """Ctrl-left followed by delete should edit at the moved cursor position."""
    command = "\n".join(
        [
            "set -euo pipefail",
            f"source {str(QWEN_TERMINAL_LIB)!r}",
            "printf 'READY\\n'",
            "if followup=\"$(read_qwen_followup)\"; then",
            "  printf 'FOLLOWUP=%s\\n' \"$followup\"",
            "else",
            "  printf 'FAILED\\n'",
            "fi",
        ]
    )
    pid, master_fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT_DIR)
        os.execvp("bash", ["bash", "-c", command])

    output = bytearray()

    def read_until(marker: bytes, timeout: float) -> bool:
        """Read terminal output until a marker appears or time expires."""
        deadline = time.monotonic() + timeout
        while marker not in output and time.monotonic() < deadline:
            readable, _, _ = select.select([master_fd], [], [], 0.05)
            if not readable:
                continue
            try:
                output.extend(os.read(master_fd, 4096))
            except OSError:
                break
        return marker in output

    try:
        assert read_until(b"READY", 2), bytes(output)
        time.sleep(0.2)
        exited_pid, _ = os.waitpid(pid, os.WNOHANG)
        assert exited_pid == 0, bytes(output)
        assert b"FAILED" not in output

        os.write(master_fd, b"hello world\x1b[1D\x7fX\r")
        assert read_until(b"FOLLOWUP=helloXworld", 2), bytes(output)
    finally:
        try:
            exited_pid, _ = os.waitpid(pid, os.WNOHANG)
            if exited_pid == 0:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        os.close(master_fd)


def test_qwen_followup_reader_handles_utf8_sequence():
    """read_qwen_followup should accept UTF-8 characters split across raw bytes."""
    command = "\n".join(
        [
            "set -euo pipefail",
            f"source {str(QWEN_TERMINAL_LIB)!r}",
            "printf 'READY\\n'",
            "if followup=\"$(read_qwen_followup)\"; then",
            "  printf 'FOLLOWUP=%s\\n' \"$followup\"",
            "else",
            "  printf 'FAILED\\n'",
            "fi",
        ]
    )
    pid, master_fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT_DIR)
        os.execvp("bash", ["bash", "-c", command])

    output = bytearray()

    def read_until(marker: bytes, timeout: float) -> bool:
        """Read terminal output until a marker appears or time expires."""
        deadline = time.monotonic() + timeout
        while marker not in output and time.monotonic() < deadline:
            readable, _, _ = select.select([master_fd], [], [], 0.05)
            if not readable:
                continue
            try:
                output.extend(os.read(master_fd, 4096))
            except OSError:
                break
        return marker in output

    try:
        assert read_until(b"READY", 2), bytes(output)
        time.sleep(0.1)
        exited_pid, _ = os.waitpid(pid, os.WNOHANG)
        assert exited_pid == 0, bytes(output)
        assert b"FAILED" not in output

        os.write(master_fd, b"hello \xc3\xb6\r")
        assert read_until(b"FOLLOWUP=hello \xc3\xb6", 2), bytes(output)
    finally:
        try:
            exited_pid, _ = os.waitpid(pid, os.WNOHANG)
            if exited_pid == 0:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        os.close(master_fd)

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


def test_base_qwen_wrapper_prompts_after_tracker_interrupt_status():
    """Tracker-interrupted queue/follow-up turns should still show the next follow-up prompt."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "should_show_qwen_followup_after_status() {" in source
    assert 'local status="\\$1"' in source
    assert '[ "\\$status" -eq 0 ]' in source
    assert '[ "\\$status" -ge 128 ]' in source
    assert '[ -n "\\${CODEX_AGENT_QUEUE_ID:-}" ] || [ "\\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ]' in source
    assert 'if should_show_qwen_followup_after_status "\\$status"; then' in source


def test_base_qwen_wrapper_hands_resume_picker_back_to_followup_prompt():
    """The base qwen wrapper should interrupt qr picker sessions after selection."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "start_qwen_picker_handoff_watcher() {" in source
    assert "is_qwen_resume_all_picker() {" in source
    assert '"\\$1" = "resume" ] && [ "\\$2" = "--all"' in source
    assert 'CODEX_AGENT_FOLLOWUP_CHAIN=1' in source
    assert 'shell_snapshots' in source
    assert 'selected_session_id="\\${snapshot_name%%.*}"' in source
    assert 'printf \'%s\\n\' "\\$selected_session_id" >"\\$selected_session_file"' in source
    assert 'kill -INT "\\$child_pid"' in source
    assert 'CODEX_AGENT_SELECTED_SESSION_FILE="\\$selected_session_file"' in source


def test_base_qwen_wrapper_interrupts_direct_followup_after_task_complete():
    """Direct qr follow-up turns should stay foreground while watching for completion."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "is_qwen_direct_followup_resume() {" in source
    assert "start_qwen_direct_followup_watcher() {" in source
    assert "find_qwen_session_file() {" in source
    assert "qwen_task_complete_count() {" in source
    assert '[ "\\$1" = "resume" ] && [ "\\${2:-}" != "" ] && [[ "\\$2" != -* ]]' in source
    assert '[ "\\${CODEX_AGENT_FOLLOWUP_CHAIN:-}" = "1" ] && [ -z "\\${CODEX_AGENT_QUEUE_ID:-}" ]' in source
    assert 'find "\\$CODEX_HOME/sessions" -type f -name "*\\$session_id.jsonl"' in source
    assert 'grep -c \'"type":"task_complete"\' "\\$session_file"' in source
    assert 'local wrapper_pid="\\$1" session_id="\\$2" initial_complete_count="\\$3"' in source
    assert 'current_count="\\$(qwen_task_complete_count "\\$session_file")"' in source
    assert '[ "\\$current_count" -gt "\\$initial_complete_count" ]' in source
    assert 'kill -INT "-\\$wrapper_pid"' in source
    assert 'start_qwen_direct_followup_watcher "\\$\\$" "\\$direct_followup_session_id" "\\$direct_followup_complete_count"' in source
    direct_branch_idx = source.index('if [ -n "\\$direct_followup_session_id" ]; then')
    foreground_exec_idx = source.index('exec "$QWEN_CODEX_NPM_PREFIX/bin/codex" \\\\', direct_branch_idx)
    background_exec_idx = source.index(') &', foreground_exec_idx)
    assert foreground_exec_idx < background_exec_idx


def test_base_qwen_wrapper_prefers_selected_picker_session_for_followup():
    """The follow-up prompt should use the picker-selected session before latest-session fallback."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")
    selected_idx = source.index('selected_session_file="\\${CODEX_AGENT_SELECTED_SESSION_FILE:-}"')
    latest_idx = source.index('latest-session-id --kind qwen --cwd "\\$PWD" --codex-home "\\$CODEX_HOME"')

    assert selected_idx < latest_idx
    assert '[ -n "\\$selected_session_file" ] && [ -s "\\$selected_session_file" ]' in source
    assert 'session_id="\\$(sed -n \'1p\' "\\$selected_session_file" 2>/dev/null || true)"' in source


def test_base_qwen_wrapper_registers_child_process_with_tracker():
    """The picker handoff path should expose the background Codex child pid to the tracker."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert 'export CODEX_AGENT_RUN_ID="\\$agent_run_id"' in source
    assert 'local child_pid handoff_watcher_pid direct_watcher_pid queued_watcher_pid status selected_session_file' in source
    assert '--pid "\\$child_pid"' in source
    assert '"\\$tracker" set-child-pid --token "\\$agent_run_id" --pid "\\$child_pid" || true' in source
    assert 'wait "\\$child_pid"' in source


def test_base_qwen_wrapper_tracks_queued_codex_child_for_hook_handoff():
    """Queued qa runs should detect task completion locally and return to follow-up."""
    source = QWEN_CODEX_LIB.read_text(encoding="utf-8")

    assert "start_qwen_queued_turn_watcher() {" in source
    assert 'find "\\$CODEX_HOME/sessions" -type f -name \'*.jsonl\' -print 2>/dev/null | grep -Fvx -f "\\$marker_file"' in source
    assert 'find "\\$CODEX_HOME/sessions" -type f -name \'*.jsonl\' -print >"\\$marker_file"' in source
    assert 'grep -q \'"type":"task_complete"\' "\\$session_file"' in source
    assert 'printf \'%s\\n\' "\\$session_id" >"\\$selected_session_file"' in source
    assert 'kill -INT "\\$child_pid"' in source
    assert 'kill -TERM "\\$child_pid"' in source
    assert 'if [ -z "\\$selected_session_file" ] && [ -z "\\$direct_followup_session_id" ] && [ -z "\\${CODEX_AGENT_QUEUE_ID:-}" ]; then' in source
    assert 'if [ -n "\\${CODEX_AGENT_QUEUE_ID:-}" ] && [ -z "\\$selected_session_file" ]; then' in source
    queue_branch_idx = source.index('if [ -n "\\${CODEX_AGENT_QUEUE_ID:-}" ] && [ -z "\\$selected_session_file" ]; then')
    tty_idx = source.index(') </dev/tty &', queue_branch_idx)
    set_child_idx = source.index('"\\$tracker" set-child-pid --token "\\$agent_run_id" --pid "\\$child_pid" || true', queue_branch_idx)
    watcher_idx = source.index('start_qwen_queued_turn_watcher "\\$child_pid" "\\$marker_file" "\\$selected_session_file"', set_child_idx)
    wait_idx = source.index('wait "\\$child_pid"', watcher_idx)
    finish_idx = source.index('finish_agent_tracking "\\$status"', wait_idx)
    assert queue_branch_idx < tty_idx < set_child_idx < watcher_idx < wait_idx < finish_idx
    assert 'status=\\$?\n    finish_agent_tracking "\\$status"\n    return "\\$status"' in source
    assert 'if should_show_qwen_followup_after_status "\\$status"; then\n  prompt_for_qwen_followup "\\$@"\nfi' in source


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
