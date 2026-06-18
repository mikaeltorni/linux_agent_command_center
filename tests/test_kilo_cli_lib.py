#!/usr/bin/env python3
"""Characterization tests for Kilo CLI installer behavior."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_LIB = ROOT_DIR / "lib" / "codex_agent_tracker.sh"
KILO_LIB = ROOT_DIR / "lib" / "kilo_cli.sh"


def run_kilo_installer(
    target_home: Path, programming_prompts_dir: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the Kilo installer function with local filesystem test doubles."""
    prompts_assignment = (
        f"PROGRAMMING_PROMPTS_DIR={str(programming_prompts_dir)!r}"
        if programming_prompts_dir
        else ":"
    )
    return subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(TRACKER_LIB)!r}",
                    f"TARGET_HOME={str(target_home)!r}",
                    prompts_assignment,
                    "KILO_TTS_VOICE=af_test",
                    "msg() { :; }",
                    'run_as_target() { "$@"; }',
                    'prewarm_codex_agent_tracker_start_voices() { printf "%s\\n" "$*" >"$TARGET_HOME/prewarm.log"; }',
                    "install_kilo_cli_wrapper",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )


def write_programming_prompt_source(root: Path) -> Path:
    """Create a minimal programming_prompts tree for Kilo installer tests."""
    prompts_dir = root / "programming_prompts"
    skill_file = (
        prompts_dir
        / "plugins"
        / "general-programming-guidelines"
        / "skills"
        / "programming-guidelines"
        / "SKILL.md"
    )
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text(
        "\n".join(
            [
                "# General Programming Guidelines",
                "Preserve the user's wording.",
                "test the change in a sandbox or temporary home directory",
                "placeholder defaults such as `0`",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return prompts_dir


def test_tracker_library_exposes_extracted_kilo_installer():
    """The tracker installer boundary should source the dedicated Kilo module."""
    tracker_source = TRACKER_LIB.read_text(encoding="utf-8")

    assert KILO_LIB.is_file()
    assert 'source "$ACC_TRACKER_LIB_DIR/kilo_cli.sh"' in tracker_source
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(TRACKER_LIB)!r}",
                    "declare -F install_kilo_cli_wrapper >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_kilo_installer_generates_tracked_wrapper_and_command_bridge():
    """The installer should generate valid tracked Kilo and ka wrappers."""
    with tempfile.TemporaryDirectory() as tmp:
        target_home = Path(tmp)

        proc = run_kilo_installer(target_home)

        kilo_wrapper = target_home / ".local" / "bin" / "kilo"
        ka_bridge = target_home / ".kilo" / "command" / "ka"
        assert proc.returncode == 0, proc.stderr
        assert kilo_wrapper.is_file()
        assert ka_bridge.is_file()
        wrapper_source = kilo_wrapper.read_text(encoding="utf-8")
        assert 'export CODEX__TTS_VOICE="${CODEX__TTS_VOICE:-af_test}"' in wrapper_source
        assert "--kind kilo" in wrapper_source
        assert "prompt_for_kilo_followup() {" in wrapper_source
        assert "kilo_args=(run --continue --auto" in wrapper_source
        assert 'exec "$HOME/.local/bin/agent-command-center" ka "$@"' in ka_bridge.read_text(
            encoding="utf-8"
        )
        assert (target_home / "prewarm.log").read_text(encoding="utf-8").strip() == (
            f"{target_home}/.codex af_test Kilo Agent"
        )

        for generated_script in (kilo_wrapper, ka_bridge):
            syntax = subprocess.run(
                ["bash", "-n", str(generated_script)],
                text=True,
                capture_output=True,
                check=False,
            )
            assert syntax.returncode == 0, syntax.stderr


def test_kilo_installer_preserves_existing_configuration():
    """The installer should not overwrite existing Kilo provider configuration."""
    with tempfile.TemporaryDirectory() as tmp:
        target_home = Path(tmp)
        config_dir = target_home / ".config" / "kilo"
        config_dir.mkdir(parents=True)
        kilo_jsonc = config_dir / "kilo.jsonc"
        opencode_json = config_dir / "opencode.json"
        kilo_jsonc.write_text('{"provider": "existing"}\n', encoding="utf-8")
        opencode_json.write_text('{"token": "preserved"}\n', encoding="utf-8")

        proc = run_kilo_installer(target_home)

        assert proc.returncode == 0, proc.stderr
        assert kilo_jsonc.read_text(encoding="utf-8") == '{"provider": "existing"}\n'
        assert opencode_json.read_text(encoding="utf-8") == '{"token": "preserved"}\n'


def test_kilo_installer_refreshes_programming_instructions():
    """Kilo should receive the canonical programming prompt during install."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target_home = root / "home"
        prompts_dir = write_programming_prompt_source(root)

        proc = run_kilo_installer(target_home, prompts_dir)

        agents_md = target_home / ".config" / "kilo" / "AGENTS.md"
        skill_md = target_home / ".kilo" / "skills" / "programming-guidelines" / "SKILL.md"
        assert proc.returncode == 0, proc.stderr
        assert agents_md.read_text(encoding="utf-8") == skill_md.read_text(encoding="utf-8")
        assert "Preserve the user's wording" in agents_md.read_text(encoding="utf-8")
        assert "temporary home directory" in skill_md.read_text(encoding="utf-8")


def test_kilo_installer_propagates_target_filesystem_failures():
    """The installer should fail when the target home cannot contain directories."""
    with tempfile.TemporaryDirectory() as tmp:
        target_home = Path(tmp) / "not-a-directory"
        target_home.write_text("occupied\n", encoding="utf-8")

        proc = run_kilo_installer(target_home)

        assert proc.returncode != 0
        assert "Not a directory" in proc.stderr
