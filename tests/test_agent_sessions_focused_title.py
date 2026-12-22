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
