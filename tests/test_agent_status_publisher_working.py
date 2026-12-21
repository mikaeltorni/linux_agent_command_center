"""test_agent_status_publisher checks: working scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_claude_spinner_line_marks_a_turn_in_progress():
    """A gerund-with-ellipsis spinner plus elapsed counter means RUNNING."""
    pane = _claude_working_pane(
        "✻ Lollygagging… (52s · ↓ 1.0k tokens · thinking with medium effort)"
    )
    assert pane_turn_in_progress(pane) is True


def test_claude_filled_circle_spinner_shows_running_afk_session():
    """A live filled-circle spinner keeps a hookless Claude session on the AFK display.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_afk_format import dashboard_entries

    now = _now()
    pane = _claude_working_pane("● Thundering… (1m 42s · ↓ 10.4k tokens)")
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=now - timedelta(minutes=9),
        pane_write_at=now - timedelta(minutes=9),
        now=now,
    )
    assert phase == PHASE_RUNNING
    row = {"tmux_name": "acc-claude-example", "kind": "claude", "phase": phase}
    assert [entry for entry, _wait in dashboard_entries({"entries": [row]}, now)] == [row]
    for text in ("● Reading 1 file… (ctrl+o to expand)", "● Churned for 14m 28s"):
        assert pane_turn_in_progress(_claude_working_pane(text)) is False, text
    print(None)


def test_claude_finished_turn_summary_is_not_in_progress():
    """``✻ Churned for 14m 28s`` is a completed-turn summary, not a spinner."""
    pane = _claude_working_pane("✻ Churned for 14m 28s")
    assert pane_turn_in_progress(pane) is False


def test_codex_working_footer_marks_a_turn_in_progress():
    """Codex's timed ``esc to interrupt`` hint means a turn is in flight."""
    pane = _codex_working_pane(
        "• Working (17s • esc to interrupt) · 1 background terminal running"
    )
    assert pane_turn_in_progress(pane) is True


def test_codex_waiting_footer_marks_a_turn_in_progress():
    """Waiting on a background terminal is still an in-flight turn."""
    pane = _codex_working_pane(
        "◦ Waiting for background terminal (1m 15s • esc to interrupt)"
    )
    assert pane_turn_in_progress(pane) is True


def test_codex_footer_elapsed_uses_only_the_live_counter():
    """The observed clock accepts hours and ignores transcript prose."""
    pane = _codex_working_pane(
        "◦ Waiting for background terminal (1h 2m 3s • esc to interrupt)"
    )
    assert codex_footer_elapsed_seconds(pane) == 3723
    assert codex_footer_elapsed_seconds("Done in 1h 2m 3s") is None


def test_grok_spinner_footer_marks_a_turn_in_progress():
    """Grok's braille spinner and elapsed counter mean a turn is in flight.

    Regression: Grok prints no ``esc to interrupt`` hint, so its working pane
    matched nothing, settled to DONE behind its empty prompt box, and never
    started a run timer while the agent was demonstrably working.
    """
    pane = _grok_working_pane(
        "     ⠸ Thinking… 15s                          5m5s ⇣79.7k [stop]"
    )
    assert pane_turn_in_progress(pane) is True


def test_grok_footer_reads_every_verb_label_and_counter_shape():
    """The verb, a subagent label, and compact counters all read as busy."""
    for footer in (
        "     ⠋ Responding… 0.4s                       5m47s ⇣103k [stop]",
        "     ⠧ Running tool… 1m 4s                    6m12s ⇣103k [stop]",
        "     ⠦ Subagent (goal plan writer): Thinking… 2m41s  2m41s ⇣1.48k [stop]",
    ):
        assert pane_turn_in_progress(_grok_working_pane(footer)) is True


def test_grok_transcript_verb_without_a_counter_is_not_in_progress():
    """The transcript's own ``◆ Thinking…`` echo must not fake a live turn."""
    pane = _grok_working_pane("   ┃  ◆ Thinking…")
    assert pane_turn_in_progress(pane) is False


def test_an_idle_grok_pane_is_not_in_progress():
    """A finished Grok turn leaves the shortcuts bar and an empty prompt."""
    pane = _grok_working_pane("      ◆ Done in 4m 12s")
    assert pane_turn_in_progress(pane) is False


def test_a_working_grok_terminal_publishes_a_running_run_clock(monkeypatch, tmp_path):
    """End to end: the Grok terminal an untracked harness left unlinked ticks."""
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-grok",
            "kind": "grok",
            "tmux_name": "acc-grok-live",
            "created_at": (now - timedelta(days=3)).isoformat(),
            "launch_env": {"KBW_IN_PROGRESS_NOTE_ID": "note-grok"},
        }
    ]
    pane = _grok_working_pane(
        "     ⠸ Thinking… 15s                          5m5s ⇣79.7k [stop]"
    )
    history = WorkHistory.load(state_dir=tmp_path)

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-grok-live",
        activity_state={},
        work_history=history,
    )

    assert entries[0].phase == PHASE_RUNNING
    assert entries[0].phase_reason == "in-flight-footer"
    # The monitor's own observation starts the clock: no turn hook wrote one.
    assert entries[0].run_started_at == now
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True
