"""test_agent_sessions checks: placement scenarios (split from tests/test_agent_sessions.py)."""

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


def test_inplace_attach_moves_the_launching_window_to_the_project(monkeypatch):
    """Route an in-place launch to its project workspace and monitor tile.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(
        monkeypatch, ProjectPlacement(workspace=4, monitor=2, tile="left")
    )

    tracker_sessions.place_current_window_for_project(
        "/repo", launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/notes.json"}
    )

    assert placed == [("0x4000012", 4, 2, "left")]
    print(None)


def test_inplace_attach_places_a_workspace_only_project(monkeypatch):
    """Route an in-place launch to its workspace-only project assignment.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4))

    tracker_sessions.place_current_window_for_project("/repo")

    assert placed == [("0x4000012", 4, None, None)]
    print(None)


def test_inplace_attach_keeps_project_workspace_when_the_view_is_unknown(monkeypatch):
    """Use the project workspace when an in-place launch cannot read the view.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4), desktop="")

    tracker_sessions.place_current_window_for_project("/repo")

    assert placed == [("0x4000012", 4, None, None)]
    print(None)


def test_inplace_attach_leaves_an_untagged_project_alone(monkeypatch):
    """An untagged project must not move the user's terminal anywhere."""
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement())

    tracker_sessions.place_current_window_for_project("/other")

    assert placed == []


def test_inplace_attach_without_a_project_path_places_nothing(monkeypatch):
    """A launch with no project path never touches the current window."""
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4))

    tracker_sessions.place_current_window_for_project("")

    assert placed == []


def test_inplace_attach_survives_a_placement_lookup_failure(monkeypatch):
    """Placement problems must never block the agent from attaching."""

    def boom(*_args, **_kwargs):
        raise OSError("no display")

    monkeypatch.setattr(tracker_sessions, "resolve_project_placement", boom)
    # Must not raise; the attach continues without placement.
    tracker_sessions.place_current_window_for_project("/repo")


@pytest.mark.parametrize(
    "assigned,window_id,expected",
    [(False, "41943051", 1), (True, "41943051", 0), (False, "", 0)],
)
def test_rescan_places_newly_discovered_project(monkeypatch, assigned, window_id, expected):
    """A home launch gains placement once; later title changes preserve manual moves."""
    entry = {"id": "discovered", "tmux_name": "acc-test", "project_path": "/home/example"}
    worktree = "/projects/.worktrees/phrase_automation/task"
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: worktree)
    def placement_for(path, **kwargs):
        return ProjectPlacement(workspace=4) if path == worktree or assigned else ProjectPlacement()

    monkeypatch.setattr(tracker_sessions, "resolve_project_placement", placement_for)
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda name: [(123, "/dev/pts/test")])
    monkeypatch.setattr(tracker_sessions, "_environ_from_pid", lambda pid: {"WINDOWID": window_id})
    placements = []
    monkeypatch.setattr(tracker_sessions, "schedule_window_placement", lambda wid, **kw: placements.append((wid, kw)))
    current = {"title": "Environment variable shorthand - no worktree"}
    for desired in ("Environment variable shorthand - task", "Environment variable shorthand - task [1 merge]"):
        tracker_sessions.rescan_live_session_titles(
            list_entries=lambda: [entry], is_live=lambda name: True,
            read_title=lambda name: current["title"],
            write_title=lambda name, title: current.update(title=title),
            compose_title=lambda entry: desired,
        )
    assert len(placements) == expected
    if expected:
        assert placements == [(window_id, {"workspace": 4, "monitor": None, "tile": None})]
