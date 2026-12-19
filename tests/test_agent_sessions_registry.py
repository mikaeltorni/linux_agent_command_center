"""test_agent_sessions checks: registry scenarios (split from tests/test_agent_sessions.py)."""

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


def test_record_list_and_touch_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/tmp/demo",
        project_name="demo",
        summary="Fix parser bug",
        tmux_name="acc-codex-deadbeef",
        session_id="deadbeefcafebabe",
        root=tmp_path,
    )
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Fix parser bug"
    assert rows[0]["project_path"] == "/tmp/demo"
    touched = tracker_sessions.touch_last_opened(entry["id"], root=tmp_path)
    assert touched is not None
    assert touched["last_opened_at"] >= entry["last_opened_at"]


def test_record_session_persists_original_prompt_for_focused_copy(tmp_path):
    """Wrapped sessions retain the clean prompt used by the copy hotkey."""
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/tmp/demo",
        project_name="demo",
        summary="Fix parser bug",
        tmux_name="acc-codex-promptcopy",
        copy_prompt="/goal fix the parser in Cursor",
        root=tmp_path,
    )

    assert entry["copy_prompt"] == "/goal fix the parser in Cursor"
    assert tracker_sessions.list_sessions(root=tmp_path)[0]["copy_prompt"] == entry[
        "copy_prompt"
    ]


def test_resolve_summary_label_uses_feature_cache(tmp_path, monkeypatch):
    """Use cached labels and a neutral fallback.

    Parameters: tmp_path - isolated state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    label_path = tracker_sessions._feature_label_path(tmp_path, "/repo", "launch-1")
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("Summarized task", encoding="utf-8")
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="launch-1",
        raw_prompt="ignored now",
        root=tmp_path,
    ) == "Summarized task"
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="raw prompt text",
        root=tmp_path,
    ) == "Task"
    print(None)


def test_session_summary_label_does_not_expire_with_project_cache(tmp_path, monkeypatch):
    """A keyed session keeps the title chosen when that session was created."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    project = "/repo"
    session_path = tracker_sessions._feature_label_path(
        tmp_path, project, "long-running-session"
    )
    project_path = tracker_sessions._feature_label_path(tmp_path, project)
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text("Initialization title", encoding="utf-8")
    project_path.write_text("Legacy project title", encoding="utf-8")
    expired = time.time() - tracker_sessions.FEATURE_LABEL_TTL_SECONDS - 1
    os.utime(session_path, (expired, expired))
    os.utime(project_path, (expired, expired))

    assert tracker_sessions.read_feature_label(
        project, "long-running-session", root=tmp_path
    ) == "Initialization title"
    assert tracker_sessions.read_feature_label(project, root=tmp_path) == ""


def test_resolve_summary_label_strips_goal_prefix_and_never_uses_raw_marker(
    tmp_path, monkeypatch
):
    """Keep prompts out of the summary when the cache is empty.

    Parameters: tmp_path - isolated state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="/goal fix console title",
        root=tmp_path,
    ) == "Task"
    plain = tracker_sessions.resolve_summary_label(
        "/repo",
        "grok",
        feature_key="",
        raw_prompt="plain task without goal",
        root=tmp_path,
    )
    assert plain == "Task"
    assert not plain.startswith("RAW:")
    assert not plain.startswith("/goal")
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="",
        root=tmp_path,
    ) == "Task"
    print(None)


def test_format_plain_row_contains_required_fields():
    row = tracker_sessions.format_plain_row(
        {
            "summary": "Add sessions",
            "project_path": "/home/user/proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "grok",
            "tmux_name": "acc-grok-abc",
            "id": "abc123",
        }
    )
    assert "Add sessions" in row
    assert "/home/user/proj" in row
    assert "2026-07-08T12:00:00+00:00" in row


def test_transfer_receiver_gets_reserved_session_tag_and_browser_badge(tmp_path):
    """Receiving sessions are durably and visibly identifiable as transfers."""
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Continue migration",
        tmux_name="acc-codex-receiver-tag",
        session_id="receiver-tag",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source"
        },
        root=tmp_path,
    )

    assert entry["session_tags"] == [tracker_sessions.TRANSFER_SESSION_TAG]
    assert "[#context-transfer]" in tracker_sessions.format_display_row(entry)


def test_mark_transfer_source_session_adds_reserved_tag_idempotently(tmp_path):
    """A transferred source keeps its prior tags and gains one reserved marker."""
    source = tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Original task",
        tmux_name="acc-claude-source-tag",
        session_id="source-tag",
        root=tmp_path,
    )
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"][source["id"]]["session_tags"] = ["existing"]

    assert tracker_sessions.mark_transfer_source_session(
        "acc-claude-source-tag", root=tmp_path
    )
    assert tracker_sessions.mark_transfer_source_session(
        "acc-claude-source-tag", root=tmp_path
    )

    updated = tracker_sessions.get_session(source["id"], root=tmp_path)
    assert updated is not None
    assert updated["session_tags"] == [
        "existing",
        tracker_sessions.TRANSFERRED_SOURCE_SESSION_TAG,
    ]
    assert "[#trasfered]" in tracker_sessions.format_display_row(updated)


def test_normal_session_has_no_transfer_session_tag(tmp_path):
    """Only actual receiver launches receive the reserved transfer marker."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Normal task",
        tmux_name="acc-claude-normal-tag",
        session_id="normal-tag",
        root=tmp_path,
    )

    assert entry["session_tags"] == []
    assert "context-transfer" not in tracker_sessions.format_display_row(entry)


def test_resolve_transfer_session_accepts_registry_id_and_tmux_name(
    monkeypatch, tmp_path
):
    """The source picker may pass either stable ACC id or tmux session name."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Continue provider switch",
        tmux_name="acc-claude-source",
        session_id="source-id",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "_session_worktree_path",
        lambda selected: str(tmp_path / "existing-worktree"),
    )

    by_id = tracker_sessions.resolve_transfer_session("source-id", root=tmp_path)
    by_tmux = tracker_sessions.resolve_transfer_session(
        "acc-claude-source", root=tmp_path
    )

    assert by_id is not None
    assert by_tmux is not None
    assert by_id["id"] == entry["id"]
    assert by_tmux["tmux_name"] == "acc-claude-source"
    assert by_id["transfer_worktree"] == str(tmp_path / "existing-worktree")


def test_resolve_transfer_session_by_window_title_uses_published_title(
    monkeypatch, tmp_path
):
    """The global hotkey can resolve the ACC row behind a focused Kitty title."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Continue provider switch",
        tmux_name="acc-claude-title",
        session_id="title-id",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "session_window_title",
        lambda selected: "Continue provider switch - transfer branch",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "_session_worktree_path",
        lambda selected: str(tmp_path / "existing-worktree"),
    )

    resolved = tracker_sessions.resolve_transfer_session_by_window_title(
        "Continue provider switch - transfer branch", root=tmp_path
    )

    assert resolved is not None
    assert resolved["id"] == entry["id"]
    assert resolved["transfer_worktree"] == str(tmp_path / "existing-worktree")
    assert tracker_sessions.resolve_transfer_session_by_window_title(
        "Unrelated terminal", root=tmp_path
    ) is None


def test_resolve_transfer_session_by_window_title_accepts_published_truncation(
    monkeypatch, tmp_path
):
    """Initial and reasserted ACC title lengths both resolve to the same row."""
    tracker_sessions.record_session(
        kind="codex",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Long transfer",
        tmux_name="acc-codex-long-title",
        session_id="long-title-id",
        root=tmp_path,
    )
    composed = "Long transfer - " + "A" * 240
    monkeypatch.setattr(
        tracker_sessions, "session_window_title", lambda _entry: composed
    )

    initial = tracker_sessions._sanitize_window_title(composed, max_length=200)
    reasserted = tracker_sessions._sanitize_window_title(composed)

    assert tracker_sessions.resolve_transfer_session_by_window_title(
        initial, root=tmp_path
    )["id"] == "long-title-id"
    assert tracker_sessions.resolve_transfer_session_by_window_title(
        reasserted, root=tmp_path
    )["id"] == "long-title-id"


def test_record_session_stores_launch_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Task",
        tmux_name="acc-codex-abc",
        session_id="abc",
        launch_env={"CODEX_AGENT_FEATURE_KEY": "k1"},
        launch_command=["codex", "fix"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    assert entry["launch_command"] == ["codex", "fix"]
    assert entry["tracker_executable"] == "/bin/agent-command-center"
    stored = tracker_sessions.get_session("abc", root=tmp_path)
    assert stored is not None
    assert stored["launch_env"]["CODEX_AGENT_FEATURE_KEY"] == "k1"


def test_record_session_reassigns_phrase_automation_note_link(tmp_path, monkeypatch):
    """A replacement launch owns the direct note link exclusively."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo/old",
        project_name="old",
        summary="Old task",
        tmux_name="acc-codex-old",
        session_id="old",
        launch_env={
            "CODEX_AGENT_FEATURE_KEY": "feature-old",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-shared",
            "PHRASE_AUTOMATION_NOTES_FILE": "/notes/shared.json",
            "PRESERVE_UNKNOWN": "yes",
        },
        root=tmp_path,
    )

    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo/new",
        project_name="new",
        summary="New task",
        tmux_name="acc-codex-new",
        session_id="new",
        launch_env={
            "CODEX_AGENT_FEATURE_KEY": "feature-new",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-shared",
            "PHRASE_AUTOMATION_NOTES_FILE": "/notes/shared.json",
        },
        root=tmp_path,
    )

    old = tracker_sessions.get_session("old", root=tmp_path)
    new = tracker_sessions.get_session("new", root=tmp_path)

    assert old is not None
    assert old["launch_env"] == {
        "CODEX_AGENT_FEATURE_KEY": "feature-old",
        "PRESERVE_UNKNOWN": "yes",
    }
    assert new is not None
    assert (
        new["launch_env"]["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"]
        == "note-shared"
    )
