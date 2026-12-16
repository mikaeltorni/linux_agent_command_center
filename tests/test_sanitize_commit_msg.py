"""Tests for the commit-msg AI-attribution sanitizer."""

from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "sanitize_commit_msg.py"


def load_module():
    """Load the commit-msg sanitizer module from the scripts directory.

    Parameters: none.
    Returns: loaded sanitize_commit_msg module object.
    """
    print("parameters=none")
    spec = importlib.util.spec_from_file_location("sanitize_commit_msg", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    print(module)
    return module


def test_private_claude_email_is_canonicalized():
    """A Claude trailer with any email collapses to Anthropic's noreply form.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    mod = load_module()
    message = (
        "Add feature\n\n"
        "Co-Authored-By: Claude <private-user-email@example.com>\n"
    )
    result = mod.sanitize_commit_message(message)
    assert "Co-Authored-By: Claude <noreply@anthropic.com>" in result
    assert "private-user-email@example.com" not in result
    print(None)


def test_openai_codex_and_ai_footers_are_removed():
    """OpenAI/Codex co-authors and AI marketing footers are stripped.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    mod = load_module()
    message = (
        "Fix bug\n\n"
        "Co-Authored-By: Codex <noreply@openai.com>\n"
        "Generated with Claude Code\n"
        "Generated with OpenAI Codex\n"
        "Claude-Session: https://example.com/private-session\n"
    )
    result = mod.sanitize_commit_message(message)
    assert "openai.com" not in result
    assert "Generated with" not in result
    assert "Claude-Session" not in result
    assert result.startswith("Fix bug")
    print(None)


def test_duplicate_claude_trailers_are_deduplicated():
    """Multiple Claude trailers collapse to a single canonical line.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    mod = load_module()
    message = (
        "Title\n\n"
        "Co-Authored-By: Claude <noreply@anthropic.com>\n"
        "Co-Authored-By: claude <other@anthropic.com>\n"
    )
    result = mod.sanitize_commit_message(message)
    assert result.count("Co-Authored-By: Claude <noreply@anthropic.com>") == 1
    print(None)


def test_message_without_ai_trailers_is_preserved():
    """A clean message keeps its body and ends with one trailing newline.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    mod = load_module()
    message = "Refactor module\n\nDetailed body line.\n"
    result = mod.sanitize_commit_message(message)
    assert result == "Refactor module\n\nDetailed body line.\n"
    print(None)


def test_main_rewrites_message_file_in_place(tmp_path):
    """The CLI entry point sanitizes the commit-msg file Git passes in.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    msg_file = tmp_path / "COMMIT_EDITMSG"
    msg_file.write_text(
        "Commit\n\nCo-Authored-By: Claude <leak@example.com>\n", encoding="utf-8"
    )
    assert mod.main([str(msg_file)]) == 0
    assert "Co-Authored-By: Claude <noreply@anthropic.com>" in msg_file.read_text(encoding="utf-8")
    assert "leak@example.com" not in msg_file.read_text(encoding="utf-8")
    print(None)


def test_main_without_argument_returns_error():
    """The CLI reports a usage error when no message file is given.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    mod = load_module()
    assert mod.main([]) == 2
    print(None)
