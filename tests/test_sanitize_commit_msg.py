"""Tests for the commit-msg AI-attribution sanitizer."""

from __future__ import annotations

import subprocess

from rust_tools import tool_path


def sanitize(tmp_path, message):
    """Clean a message file through the hook program.

    Parameters: tmp_path - pytest temporary directory; message - message text or bytes.
    Returns: the cleaned message in the type that was given.
    """
    print(f"tmp_path={tmp_path} message={message!r}")
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_bytes(message if isinstance(message, bytes) else message.encode())
    done = subprocess.run([tool_path("acc-commit-msg"), path], capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    result = path.read_bytes()
    result = result if isinstance(message, bytes) else result.decode()
    print(repr(result))
    return result


def test_agent_coauthor_trailers_are_removed(tmp_path):
    """Every harness's co-author trailer is removed whatever email it carries.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for trailer in (
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "Co-Authored-By: Claude <private-user-email@example.com>",
        "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>",
        "Co-Authored-By: Claude Code",
        "Co-authored-by: Codex <noreply@openai.com>",
        "Co-authored-by: Codex noreply@openai.com",
        "Co-authored-by: Codex <199175422+chatgpt-codex-connector[bot]@users.noreply.github.com>",
        "Co-Authored-By: Mistral Vibe <vibe@mistral.ai>",
        "Co-authored-by: Cursor <cursoragent@cursor.com>",
        "Co-Authored-By: OpenRouter <noreply@openrouter.ai>",
        "Co-Authored-By: Grok <noreply@x.ai>",
        "Co-Authored-By: Cline <noreply@cline.bot>",
        "Co-Authored-By: OpenCode <noreply@opencode.ai>",
        "Co-Authored-By: Qwen-Coder <qwen-coder@alibabacloud.com>",
        "Co-authored-by: Gemini CLI <gemini@example.com>",
        "Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>",
    ):
        result = sanitize(tmp_path, f"Add feature\n\nBody\n\n{trailer}\n")
        assert result == "Add feature\n\nBody\n", trailer
    print(None)


def test_openai_codex_and_ai_footers_are_removed(tmp_path):
    """OpenAI/Codex co-authors and AI marketing footers are stripped.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    message = (
        "Fix bug\n\n"
        "Co-Authored-By: Codex <noreply@openai.com>\n"
        "Generated with Claude Code\n"
        "Generated with OpenAI Codex\n"
        "Claude-Session: https://example.com/private-session\n"
    )
    result = sanitize(tmp_path, message)
    assert "openai.com" not in result
    assert "Generated with" not in result
    assert "Claude-Session" not in result
    assert result.startswith("Fix bug")
    print(None)


def test_human_coauthors_are_preserved(tmp_path):
    """People stay credited, even beside an agent or with an agent-like name.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for trailer in (
        "Co-authored-by: Jane Doe <jane@example.com>",
        "Co-authored-by: Claude Monet <claude.monet@example.com>",
        "Co-authored-by: Eric Example <eric@openai.com>",
    ):
        message = f"Title\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n{trailer}\n"
        assert sanitize(tmp_path, message) == f"Title\n\n{trailer}\n", trailer
    print(None)


def test_message_without_ai_trailers_is_preserved(tmp_path):
    """A clean message keeps its body and ends with one trailing newline.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    message = "Refactor module\n\nDetailed body line.\n"
    result = sanitize(tmp_path, message)
    assert result == "Refactor module\n\nDetailed body line.\n"
    print(None)


def test_bytes_that_are_not_utf8_survive(tmp_path):
    """A Latin-1 message keeps its bytes and still loses the agent trailer.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    message = b"Caf\xe9\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
    assert sanitize(tmp_path, message) == b"Caf\xe9\n"
    print(None)


def test_bad_arguments_are_errors(tmp_path):
    """A missing argument exits with 2 and a missing file with 1.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    hook = tool_path("acc-commit-msg")
    assert subprocess.run([hook], capture_output=True).returncode == 2
    assert subprocess.run([hook, tmp_path / "missing"], capture_output=True).returncode == 1
    print(None)


def test_mistral_vibe_attribution_is_removed(tmp_path):
    """Mistral Vibe co-author trailers and Generated by/with footers are stripped.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    message = (
        "Fix parser\n\n"
        "Generated by Mistral Vibe.\n"
        "Generated with Mistral Vibe\n"
        "Co-Authored-By: Mistral Vibe <vibe@mistral.ai>\n"
    )
    result = sanitize(tmp_path, message)
    assert "Mistral" not in result
    assert "vibe@mistral.ai" not in result
    assert "Generated by" not in result
    assert "Generated with" not in result
    assert result == "Fix parser\n"
    print(None)
