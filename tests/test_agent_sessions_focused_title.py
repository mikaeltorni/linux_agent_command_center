"""test_agent_sessions checks: focused_title scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


def test_focused_title_lookup_reads_only_matching_summary_transcripts(monkeypatch):
    """A large bookmark registry must not delay a focused history request."""
    rows = [dict(id=str(i), summary=f"Unrelated task {i}") for i in range(1200)]
    chosen = dict(id="chosen", summary="Workspace highlight boundary")
    rows.append(chosen)
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: rows)
    seen = []

    def title(entry):
        seen.append(entry["id"])
        assert entry["id"] == "chosen", "unrelated transcript scanned"
        return "Workspace highlight boundary - acc_fix-boundary ·2"

    monkeypatch.setattr(tracker_sessions, "session_window_title", title)
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: "/worktree")
    resolved = tracker_sessions.resolve_transfer_session_by_window_title(
        "Workspace highlight boundary - acc_fix-boundary ·2")
    assert resolved["id"] == "chosen"
    assert seen == ["chosen"]
    seen.clear()
    assert tracker_sessions.resolve_transfer_session_by_window_title("Unregistered window") is None
    assert seen == []


def test_focused_title_lookup_accepts_changed_count_but_checks_worktree(monkeypatch):
    """The dynamic count badge is decoration; the worktree remains identity."""
    chosen = dict(id="chosen", summary="Task")
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: [chosen])
    monkeypatch.setattr(tracker_sessions, "session_window_title", lambda entry: "Task - wt ·3")
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: "/wt")
    assert tracker_sessions.resolve_transfer_session_by_window_title("Task - wt ·2")["id"] == "chosen"
    assert tracker_sessions.resolve_transfer_session_by_window_title("Task - other ·3") is None


def test_focused_registry_ranking(monkeypatch):
    """Prefer the project, then tmux, preserving registry order on ties.
    Parameters: monkeypatch - replace registry reads with local rows.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    rows = [
        dict(summary="Fix  this", tmux_name="window"),
        dict(summary="Fix this", project_path="/repo/project/"),
        dict(summary="Fix this", project_path="/repo/project", tmux_name="other"),
        dict(summary=""),
    ]
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: rows)
    for title, index in [("Fix this", 0), ("Fix this window project", 1),
                         (" Fix this project other ", 2), ("other", None), (" ", None)]:
        result = tracker_sessions.resolve_session_by_window_title(title)
        assert result is (rows[index] if index is not None else None), title
    print(None, file=sys.stderr)
