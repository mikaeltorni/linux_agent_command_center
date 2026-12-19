"""test_worktree_transfer checks: prompt scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


def test_build_transfer_prompt_worktree_and_user_text():
    prompt = build_transfer_prompt(
        worktree_path="/projects/.worktrees/demo",
        user_prompt="finish auth",
        note_text="OAuth task",
    )
    assert "/projects/.worktrees/demo" in prompt
    assert TRANSFER_USER_INSTRUCTION_HEADER in prompt
    assert "finish auth" in prompt
    assert "Original task note: OAuth task" in prompt
    assert TRANSFER_READ_HISTORY_INSTRUCTION not in prompt
    assert "decide whether any work remains" in prompt
    assert "ask the user one concise clarification question" in prompt
    assert "Read the transcript through its final line" in prompt
    assert "Treat the source as interrupted only" in prompt
    assert "normal final response" in prompt
    assert "agent-command-center sessions close-transfer-source" not in prompt


def test_build_transfer_prompt_empty_free_text_reads_history():
    prompt = build_transfer_prompt(
        worktree_path="/wt",
        user_prompt="",
        transcript_path="/wt/tmp/t.md",
    )
    assert TRANSFER_READ_HISTORY_INSTRUCTION in prompt
    assert "Chat transcript file: /wt/tmp/t.md" in prompt


def test_build_transfer_prompt_requires_receiver_to_close_source_with_tool():
    """A source-backed plan gives the receiver the narrow closure command."""
    prompt = build_transfer_prompt(
        worktree_path="/wt",
        transcript_path="/wt/tmp/t.md",
        close_source=True,
    )
    assert "make a shell tool call" in prompt
    assert "agent-command-center sessions close-transfer-source" in prompt
