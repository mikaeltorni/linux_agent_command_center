"""test_agent_status_publisher checks: outline scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_outline_publisher_sends_terminal_banners_to_the_shared_frame_host(
    monkeypatch,
):
    """CXn and rate-limit text travel through the existing top-left label input."""
    banner = object()
    monkeypatch.setattr(
        publisher,
        "terminal_banners_for_entries",
        lambda _entries, **_kwargs: {"note-2": banner},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=_now(),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
        codex_instance="2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["rate_limit_timers"] == {"note-2": banner}


def test_outline_publisher_sends_note_tags_to_the_shared_frame_host(
    monkeypatch, tmp_path
):
    """Linked-note catalog names travel through the outline tags input."""
    from agent_note_tags import NoteTagsBanner

    banner = NoteTagsBanner(names=("urgent", "review"))
    monkeypatch.setattr(
        publisher,
        "note_tags_for_entries",
        lambda _entries, **_kwargs: {"note-2": banner},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=_now(),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["note_tags"] == {"note-2": banner}


def test_outline_publisher_sends_activity_ages_to_the_top_right_label(monkeypatch):
    """The grey ``N ago`` label rides the same outline sync as the CX banner."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-2",
        phase=PHASE_RUNNING,
        last_activity_at=_now() - timedelta(minutes=2),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)

    ages = syncer.sync.call_args.kwargs["activity_ages"]
    assert set(ages) == {"note-2"}
    assert ages["note-2"].text(_now().timestamp()) == "2m ago"


def test_outline_publisher_survives_an_activity_age_failure(monkeypatch):
    """A broken age source must never cost the terminal its outline."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )

    def _boom(_rows):
        raise RuntimeError("no ages")

    monkeypatch.setattr(publisher, "activity_ages_for_entries", _boom)
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["activity_ages"] == {}


def test_outline_age_label_uses_the_worktree_change_time(monkeypatch):
    """The terminal label ages by file changes, not by terminal activity."""
    changed = _now() - timedelta(hours=2)
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int(changed.timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
        note_id="note-3",
        project_path="/repo/wt",
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)

    ages = syncer.sync.call_args.kwargs["activity_ages"]
    assert ages["note-3"].text(_now().timestamp()) == "2h ago"


def test_outline_publisher_routes_each_project_workflow_to_its_terminal(tmp_path):
    """Two agents receive the workflow path for their own launch project."""
    syncer = MagicMock()
    syncer.sync.return_value = {}
    projects = [tmp_path / "one", tmp_path / "two"]
    entries = [
        AgentStatusEntry(
            key=f"session-{index}",
            phase="RUNNING",
            last_activity_at=_now(),
            kind="codex",
            tmux_name=f"acc-codex-{index}",
            project_path=str(project),
        )
        for index, project in enumerate(projects)
    ]

    apply_outlines_from_entries(entries, outline_sync=syncer)

    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        f"acc-codex-{index}": str(project)
        for index, project in enumerate(projects)
    }


def test_outline_publisher_prefers_the_sessions_own_workflow_file(tmp_path, monkeypatch):
    """Route the external plan to the registered session's outline.

    Parameters: tmp_path - isolated project and state root; monkeypatch - environment override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    project = tmp_path / "project"
    state = tmp_path / "state"
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(state))
    syncer = MagicMock()
    entry = AgentStatusEntry(
        key="session-one", phase="RUNNING", last_activity_at=_now(),
        kind="codex", tmux_name="acc-codex-one", project_path=str(project),
    )
    plan = state / "workflow/session-one.md"
    registry = [{
        "id": "session-one", "tmux_name": "acc-codex-one", "project_path": str(project),
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }]

    apply_outlines_from_entries([entry], outline_sync=syncer, registry_rows=registry)

    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        "acc-codex-one": str(plan)
    }
    registry[0]["launch_env"]["ACC_WORKFLOW_FILE"] = str(
        state / "workflow/another-session.md"
    )
    apply_outlines_from_entries([entry], outline_sync=syncer, registry_rows=registry)
    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        "acc-codex-one": str(project)
    }
    print(None)


def test_outline_publisher_sends_completion_identity_only_for_done():
    syncer = MagicMock()
    ready = AgentStatusEntry(
        key="ready", phase="DONE", last_activity_at=_now(), last_worked_at=_now(),
        ready_completed_at=_now(),
        tmux_name="acc-ready",
    )
    running = AgentStatusEntry(
        key="running", phase="RUNNING", last_activity_at=_now(), last_worked_at=_now(),
        tmux_name="acc-running",
    )
    apply_outlines_from_entries([ready, running], outline_sync=syncer)
    assert syncer.sync.call_args.kwargs["completion_ids"] == {"acc-ready": _now().isoformat()}


def test_outline_publisher_omits_completions_marked_read_in_unread_state(tmp_path):
    """Verify completions marked read in model-status-unread.json do not flash the terminal border.

    Parameters: tmp_path - isolated state directory for model-status-unread.json.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    completed = _now()
    later = completed + timedelta(seconds=15)
    unread_file = tmp_path / "model-status-unread.json"
    unread_file.write_text(
        json.dumps([
            ["session-read", {"phase": "DONE", "unread": False, "confirmed": True, "completedAt": completed.isoformat()}],
            ["session-unread", {"phase": "DONE", "unread": True, "confirmed": True, "completedAt": completed.isoformat()}],
            ["session-newer", {"phase": "DONE", "unread": False, "confirmed": True, "completedAt": completed.isoformat()}],
        ]),
        encoding="utf-8",
    )
    syncer = MagicMock()
    read_entry = AgentStatusEntry(
        key="session-read", phase="DONE",
        last_activity_at=completed, last_worked_at=completed,
        ready_completed_at=completed, tmux_name="acc-read",
    )
    unread_entry = AgentStatusEntry(
        key="session-unread", phase="DONE",
        last_activity_at=completed, last_worked_at=completed,
        ready_completed_at=completed, tmux_name="acc-unread",
    )
    newer_entry = AgentStatusEntry(
        key="session-newer", phase="DONE",
        last_activity_at=later, last_worked_at=later,
        ready_completed_at=later, tmux_name="acc-newer",
    )
    apply_outlines_from_entries(
        [read_entry, unread_entry, newer_entry],
        outline_sync=syncer,
        state_dir=tmp_path,
    )
    assert syncer.sync.call_args.kwargs["completion_ids"] == {
        "acc-unread": completed.isoformat(),
        "acc-newer": later.isoformat(),
    }
    print(None)
