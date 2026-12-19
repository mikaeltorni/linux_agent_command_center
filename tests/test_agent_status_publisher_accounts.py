"""test_agent_status_publisher checks: accounts scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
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


def test_published_row_carries_the_chatgpt_account_it_was_launched_on(monkeypatch):
    """Consumers need ACC_CODEX_INSTANCE to read the right account's limits."""
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    registry = [
        {
            "id": "sess-ca2",
            "kind": "codex",
            "tmux_name": "acc-codex-ca2",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-ca2",
                "ACC_CODEX_INSTANCE": "2",
                "CODEX_HOME": "/home/mk/.codex-account-2",
            },
        },
        {
            "id": "sess-default",
            "kind": "codex",
            "tmux_name": "acc-codex-default",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-default",
            },
        },
    ]
    panes = {"acc-codex-ca2": "› \n", "acc-codex-default": "› \n"}
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 2)
    entries = build_agent_status_entries(
        {},
        registry,
        now=now,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state={},
    )
    by_note = {e.note_id: e for e in entries}
    assert by_note["note-ca2"].codex_instance == "2"
    assert by_note["note-ca2"].as_dict()["codex_instance"] == "2"
    # An unpinned launch follows the same persisted account as bare ``ca``.
    assert by_note["note-default"].codex_instance == "2"
    assert by_note["note-default"].as_dict()["codex_instance"] == "2"


def test_published_unpinned_codex_row_defaults_to_primary_account(monkeypatch):
    """A primary-only setup still publishes the CX1 identity."""
    now = _now()
    registry = [
        {
            "id": "sess-primary",
            "kind": "codex",
            "tmux_name": "acc-codex-primary",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-primary",
            },
        }
    ]
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 1)

    entries = build_agent_status_entries(
        {},
        registry,
        now=now,
        capture_pane=lambda _name: "› \n",
        tmux_has_session=lambda _name: True,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "1"
    assert entries[0].as_dict()["codex_instance"] == "1"


def test_published_direct_codex_row_carries_the_chatgpt_account_it_was_launched_on():
    """Direct Codex wrapper registrations publish their explicit CX account."""
    now = _now()
    state = {
        "agents": {
            "direct-ca2": {
                "token": "direct-ca2",
                "kind": "codex",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=1)).isoformat(),
                "phrase_automation_note_id": "note-direct-ca2",
                "codex_instance": "2",
            }
        }
    }

    entries = build_agent_status_entries(
        state,
        [],
        now=now,
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: False,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "2"
    assert entries[0].as_dict()["codex_instance"] == "2"


def test_published_direct_unpinned_codex_row_follows_selected_account(monkeypatch):
    """Legacy direct rows follow the latest account selected by ``caN``."""
    now = _now()
    state = {
        "agents": {
            "direct-default": {
                "token": "direct-default",
                "kind": "codex",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=1)).isoformat(),
                "phrase_automation_note_id": "note-direct-default",
            }
        }
    }
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 2)

    entries = build_agent_status_entries(
        state,
        [],
        now=now,
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: False,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "2"
    assert entries[0].as_dict()["codex_instance"] == "2"
