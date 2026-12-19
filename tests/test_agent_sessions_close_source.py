"""test_agent_sessions checks: close_source scenarios (split from tests/test_agent_sessions.py)."""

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


def test_close_transfer_source_kills_only_authorized_source(monkeypatch, tmp_path):
    """Receiver metadata authorizes one old tmux session, never the caller."""
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Source",
        tmux_name="acc-claude-source",
        session_id="source",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source"
        },
        root=tmp_path,
    )
    live = {"acc-claude-source", "acc-codex-receiver"}
    events: list[str] = []
    monkeypatch.setattr(
        tracker_sessions, "current_tmux_session_name", lambda: "acc-codex-receiver"
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", live.__contains__)

    def kill(name):
        events.append(f"kill:{name}")
        if events.count(f"kill:{name}") > 1:
            live.discard(name)

    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", kill)

    def before_close(source, closing):
        events.append(f"suppress:{source['id']}:{closing}")
        return True

    assert tracker_sessions.close_transfer_source(root=tmp_path, before_close=before_close) == (
        False, "source_session_close_failed"
    )
    assert tracker_sessions.get_session("source", root=tmp_path) is not None
    closed, reason = tracker_sessions.close_transfer_source(root=tmp_path, before_close=before_close)

    assert (closed, reason) == (True, "closed")
    assert events == [
        "suppress:source:True", "kill:acc-claude-source", "suppress:source:False",
        "suppress:source:True", "kill:acc-claude-source",
    ]
    assert tracker_sessions.get_session("source", root=tmp_path) is None
    assert tracker_sessions.get_session("receiver", root=tmp_path) is not None


def test_close_transfer_source_refuses_unmarked_or_self_source(monkeypatch, tmp_path):
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions, "current_tmux_session_name", lambda: "acc-codex-receiver"
    )
    assert tracker_sessions.close_transfer_source(root=tmp_path) == (
        False,
        "not_a_transfer_receiver",
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-codex-receiver"
        },
        root=tmp_path,
    )
    assert tracker_sessions.close_transfer_source(root=tmp_path) == (
        False,
        "refusing_to_close_current_session",
    )


def test_close_transfer_source_cli_reports_success(monkeypatch, tmp_path, capsys):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "close_transfer_source", lambda **_kwargs: (True, "closed"))
    args = tracker.parse_args(["sessions", "close-transfer-source"])
    assert tracker.run_cli(args) == 0
    assert "Closed transferred source session" in capsys.readouterr().out


def test_transfer_source_close_does_not_announce_old_agent_finish(monkeypatch):
    """A receiver takeover closes the old pane without speaking its old task."""
    tracker = load_tracker_module()
    state = {
        "agents": {"old-token": {
            "token": "old-token", "kind": "codex", "label": "Old wall tracking",
            "feature_key": "launch-old-wall", "voice": "af_test",
            "agent_display": "Codex Agent", "project_name": "webar-demo",
        }},
        "qwen_queue": [],
    }
    source = {"id": "old-source", "launch_env": {"CODEX_AGENT_FEATURE_KEY": "launch-old-wall"}}
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext(state))
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda _state: [])
    monkeypatch.setattr(tracker, "maybe_capture_wrapped_runtime_session_id", lambda *_args: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda _state: None)
    announcements = []
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *_args: announcements.append(True))

    def close(*, before_close):
        assert before_close(source, True)
        return True, "closed"

    monkeypatch.setattr(tracker, "close_transfer_source", close)
    assert tracker.cmd_sessions_close_transfer_source(None) == 0
    assert tracker.cmd_finish(type("Args", (), {"token": "old-token", "status": 0})()) == 0
    assert announcements == []
