"""Regression checks for saved image prompts reopened as native resumes."""

import subprocess
from pathlib import Path

import pytest

import tracker_sessions


@pytest.mark.parametrize("kind", ["codex", "qwen", "openrouter", "nvidia", "api"])
@pytest.mark.parametrize("image_flag", ["--image", "-i"])
def test_image_launch_resumes_without_prompt_arguments(kind, image_flag):
    """Resume the exact conversation without replaying initial attachments.

    Parameters: kind - Codex-style provider; image_flag - accepted attachment spelling.
    Returns: None.
    """
    print(f"kind={kind}, image_flag={image_flag}")
    entry = {"kind": kind, "launch_command": [
        "/bin/codex", "--yolo", "-m", "gpt-6.1-sol", "-c",
        'model_reasoning_effort="high"', image_flag, "/saved/first.png",
        image_flag, "/saved/second.png", "--", "/goal Fix the original bug now",
    ]}
    expected = ["/bin/codex", "--yolo"]
    if kind not in tracker_sessions.LAUNCHER_MODEL_KINDS:
        expected += ["-m", "gpt-6.1-sol"]
    expected += ["-c", 'model_reasoning_effort="high"', "--cd", "/repo",
                 "resume", "019f43ba-b518-76e1-8e18-42818648729e"]
    assert tracker_sessions.build_restore_command(
        entry, runtime_session_id="019f43ba-b518-76e1-8e18-42818648729e",
        resume_path="/repo",
    ) == expected
    print(None)


@pytest.mark.parametrize("prompt", ["normal multi-word prompt", "--help", ""])
def test_separator_marks_prompt_boundary(prompt):
    """Treat all text after the launch separator as the original prompt.

    Parameters: prompt - positional original prompt, including option-like text.
    Returns: None.
    """
    print(f"prompt={prompt}")
    entry = {"kind": "codex", "launch_command": ["codex", "--yolo", "--", prompt]}
    assert tracker_sessions.build_restore_command(
        entry, runtime_session_id="exact-runtime"
    ) == ["codex", "--yolo", "resume", "exact-runtime"]
    print(None)


def test_resume_arguments_parse_in_installed_codex():
    """Check the screenshot's rebuilt argv through native informational parsing.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    native = Path.home() / ".local/share/linux_codex_claude_code_setup/npm/bin/codex"
    if not native.is_file():
        pytest.skip("Native Codex parser is not installed")
    entry = {"kind": "codex", "launch_command": [
        str(native), "--yolo", "-m", "gpt-6.1-sol", "-c",
        'model_reasoning_effort="high"', "--image", "/saved/screenshot.png",
        "--", "/goal original task",
    ]}
    argv = tracker_sessions.build_restore_command(
        entry, runtime_session_id="019f43ba-b518-76e1-8e18-42818648729e",
        resume_path="/home/mk/projects/agent_command_center",
    )
    result = subprocess.run([*argv, "--help"], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "Usage: codex resume" in result.stdout
    print(None)


def test_observed_model_is_inserted_before_prompt_separator():
    """Keep model recovery flags ahead of an explicit prompt boundary.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entry = {"kind": "codex", "observed_model": "gpt-6.1-sol",
             "launch_command": ["codex", "--yolo", "--", "--help"]}
    assert tracker_sessions.build_restore_command(
        entry, runtime_session_id="exact-runtime"
    ) == ["codex", "--yolo", "-m", "gpt-6.1-sol", "resume", "exact-runtime"]
    assert entry["launch_command"] == ["codex", "--yolo", "--", "--help"]
    print(None)
