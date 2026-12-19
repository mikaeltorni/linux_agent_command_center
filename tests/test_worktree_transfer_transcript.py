"""test_worktree_transfer checks: transcript scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


def test_capture_session_transcript_reads_every_pane_from_oldest_history():
    """A source session includes every pane, joined, from history start to end."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(list(argv))
        if argv[1] == "list-panes":
            return subprocess.CompletedProcess(
                argv,
                0,
                stdout="%1\tmain:0.0\n%2\tmain:1.0\n",
                stderr="",
            )
        pane = argv[-1]
        body = "oldest line\nlatest line" if pane == "%1" else "tool pane end"
        return subprocess.CompletedProcess(argv, 0, stdout=body, stderr="")

    transcript = capture_session_transcript("acc-source", runner=run)

    assert transcript is not None
    assert "## tmux pane main:0.0 (%1)" in transcript
    assert "oldest line\nlatest line" in transcript
    assert "## tmux pane main:1.0 (%2)" in transcript
    assert "tool pane end" in transcript
    captures = [argv for argv in calls if argv[1] == "capture-pane"]
    assert [argv[-1] for argv in captures] == ["%1", "%2"]
    assert all(argv[2:8] == ["-p", "-J", "-S", "-", "-E", "-"] for argv in captures)


def test_capture_session_transcript_falls_back_to_direct_target():
    """Older tmux/list failures still capture the selected session itself."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(list(argv))
        if argv[1] == "list-panes":
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no")
        return subprocess.CompletedProcess(argv, 0, stdout="whole pane", stderr="")

    assert capture_session_transcript("acc-source", runner=run) == "whole pane"
    assert calls[-1][-1] == "acc-source"


def test_write_transfer_transcript(tmp_path: Path):
    path = write_transfer_transcript(str(tmp_path), "body text", compact=False)
    assert path is not None
    assert Path(path).is_file()
    assert "body text" in Path(path).read_text(encoding="utf-8")


def test_concurrent_transfers_in_same_worktree_keep_distinct_transcripts(tmp_path: Path):
    """A shared timestamp and directory cannot overwrite another source chat."""
    stamp = datetime(2026, 9, 25, 12, 38, 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(
            lambda body: write_transfer_transcript(str(tmp_path), body, now=stamp),
            ("first source", "second source"),
        ))
    assert all(paths)
    assert paths[0] != paths[1]
    assert "first source" in Path(paths[0]).read_text(encoding="utf-8")
    assert "second source" in Path(paths[1]).read_text(encoding="utf-8")
