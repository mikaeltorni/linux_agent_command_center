"""test_agent_status_publisher checks: goal scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_codex_goal_store_marks_only_active_matching_thread(tmp_path):
    """Codex goal state comes from the selected account and exact thread."""
    import sqlite3

    from agent_status_publisher import codex_thread_has_active_goal

    home = tmp_path / "account"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, status TEXT)")
        db.executemany("INSERT INTO thread_goals VALUES (?, ?)", [
            ("active-thread", "active"), ("paused-thread", "paused"),
            ("complete-thread", "complete"),
        ])
    registry = {"kind": "codex", "runtime_session_id": "active-thread",
                "launch_env": {"CODEX_HOME": str(home)}}
    assert codex_thread_has_active_goal(registry) is True
    registry["runtime_session_id"] = "paused-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["runtime_session_id"] = "complete-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["runtime_session_id"] = "unknown-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["launch_env"]["CODEX_HOME"] = str(tmp_path / "other")
    assert codex_thread_has_active_goal(registry) is False


def test_codex_goal_state_reaches_published_run(tmp_path):
    """The exact account goal reaches ACC's published terminal row."""
    import sqlite3

    home = tmp_path / "account"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, status TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?)", ("thread-1", "active"))
    now = _now()
    registry = [{"id": "session-1", "kind": "codex",
                 "tmux_name": "acc-codex-goal", "runtime_session_id": "thread-1",
                 "launch_env": {"CODEX_HOME": str(home)}}]
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: _codex_working_pane("Working (21s • esc to interrupt)"),
        tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {},
        activity_state={},
    )
    row = entries[0].as_dict(now=now)
    assert row["goal_active"] is True


def test_the_goal_status_line_marks_a_run_as_goal_driven():
    """Claude's armed ``/goal`` hook paints its own right-aligned status line."""
    pane = _claude_working_pane(
        "✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)"
    ) + "                                      ◎ /goal active (19m)\n"
    assert pane_has_active_goal(pane) is True


def test_prose_mentioning_a_goal_is_not_a_goal_driven_run():
    """Only the rendered status line counts; transcript chatter never does."""
    pane = _claude_working_pane(
        "● Reminder: run /goal active work through the ledger first."
    )
    assert pane_has_active_goal(pane) is False
    assert pane_has_active_goal("") is False


def test_a_goal_driven_terminal_publishes_the_goal_flag(monkeypatch, tmp_path):
    """End to end: the published row tells consumers to paint the timer purple."""
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-goal",
            "kind": "claude",
            "tmux_name": "acc-claude-goal",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
        }
    ]
    pane = _claude_working_pane(
        "✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)"
    ) + "                                      ◎ /goal active (19m)\n"

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-claude-goal",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is True
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True
    assert row["goal_active"] is True
    assert activity_ages_for_entries([row])["acc-claude-goal"].rgb == GOAL_TIMER_RGB


def test_a_terminal_without_a_goal_publishes_the_plain_yellow_timer():
    """The purple must stay opt-in: an ordinary run keeps RUNNING yellow."""
    now = _now()
    entries = [
        AgentStatusEntry(
            key="k",
            phase=PHASE_RUNNING,
            last_activity_at=now,
            tmux_name="acc-claude-plain",
            run_started_at=now,
        )
    ]

    row = build_status_snapshot(entries, now=now)["entries"][0]

    assert row["goal_active"] is False
    assert activity_ages_for_entries([row])["acc-claude-plain"].rgb == RUN_TIMER_RGB


def test_a_vibe_goal_mode_launch_publishes_an_active_goal(tmp_path):
    """Vibe has no native goal store; its ``Goal:`` launch prompt is the goal.

    Parameters: tmp_path - isolated ACC state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [
        {
            "id": "sess-vibe-goal",
            "kind": "vibe",
            "tmux_name": "acc-vibe-goal",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
            "copy_prompt": "Goal: fix tests",
        }
    ]
    pane = _claude_working_pane("✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)")

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-vibe-goal",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is True
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True
    assert row["goal_active"] is True
    assert activity_ages_for_entries([row])["acc-vibe-goal"].rgb == GOAL_TIMER_RGB
    print(None)


def test_a_vibe_launch_without_goal_mode_keeps_the_yellow_timer(tmp_path):
    """Only a ``Goal:`` prompt drives a vibe session; plain launches stay yellow.

    Parameters: tmp_path - isolated ACC state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [
        {
            "id": "sess-vibe-plain",
            "kind": "vibe",
            "tmux_name": "acc-vibe-plain",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
            "copy_prompt": "fix tests",
        }
    ]
    pane = _claude_working_pane("✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)")

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-vibe-plain",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is False
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["goal_active"] is False
    assert activity_ages_for_entries([row])["acc-vibe-plain"].rgb == RUN_TIMER_RGB
    print(None)


def test_goal_sharing_the_custom_statusline_row_is_detected():
    """Detect the goal glyph beside custom statusline text, but not quoted copies.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    row = "  Opus 5.6 · medium | 107.2k/1.0M (27%) | +0/-0 | $1.91" + " " * 40 + "◎ /goal active (6m)"
    rule = "─" * 60
    footer = "\n  ⏵⏵ bypass permissions on · 1 shell · esc to interrupt\n"
    assert pane_has_active_goal(f"● Working\n{rule}\n❯ \n{rule}\n{row}{footer}") is True
    plain = "  Opus 5.6 · medium | $1.91"
    for label, pane in {
        "transcript": f"{row}\n{rule}\n❯ \n{rule}\n{plain}{footer}",
        "draft": f"{rule}\n❯ {row}\n{rule}\n{plain}{footer}",
        "no input box": f"{row}\n",
    }.items():
        assert pane_has_active_goal(pane) is False, label
    print(None)
