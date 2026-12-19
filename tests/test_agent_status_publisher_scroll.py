"""test_agent_status_publisher checks: scroll scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_ordinary_scroll_is_not_classified_as_agent_write():
    """Classifier: sticky-prompt scroll up/down must not look like an agent append."""
    from agent_status_publisher import _body_lines_without_bare_prompt

    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    bottom_lines = activity_content_lines(at_bottom)
    up_lines = activity_content_lines(scrolled_up)
    # Body near the box really changed (skeptic case).
    assert bottom_lines != up_lines
    seen_body = set(_body_lines_without_bare_prompt(bottom_lines))
    assert (
        is_agent_write_change(
            bottom_lines,
            up_lines,
            empty_prompt_present=True,
            seen_body_lines=seen_body,
        )
        is False
    )
    # Scroll back down: re-show live-bottom lines already in the session set.
    seen_body |= set(_body_lines_without_bare_prompt(up_lines))
    assert (
        is_agent_write_change(
            up_lines,
            bottom_lines,
            empty_prompt_present=True,
            seen_body_lines=seen_body,
        )
        is False
    )


def test_scroll_only_does_not_refresh_pane_last_write():
    """update_pane_activity must not invent a write from ordinary scroll."""
    now = datetime(2026, 7, 28, 12, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled = _realistic_sticky_prompt_scroll_pair()

    # Fingerprint may differ (viewport body changed); that alone is not a write.
    assert pane_write_fingerprint(at_bottom) != pane_write_fingerprint(scrolled)

    update_pane_activity("acc-scroll", at_bottom, now=now, state=state)
    later = now + timedelta(seconds=20)
    last_write = update_pane_activity(
        "acc-scroll", scrolled, now=later, state=state
    )
    assert last_write is None
    # Content store advances so a later real append can still be detected.
    assert state["acc-scroll"]["fingerprint"] == pane_write_fingerprint(scrolled)


def test_real_agent_line_near_box_still_updates_activity():
    """New agent content just above the live box must still count as a write."""
    now = datetime(2026, 7, 28, 12, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    before = "context line\nprior agent line\n│ > \n"
    after = "context line\nprior agent line\nbrand new agent output\n│ > \n"

    assert pane_write_fingerprint(before) != pane_write_fingerprint(after)
    assert is_agent_write_change(
        activity_content_lines(before),
        activity_content_lines(after),
        empty_prompt_present=True,
    )

    update_pane_activity("acc-write", before, now=now, state=state)
    wrote_at = now + timedelta(seconds=2)
    last_write = update_pane_activity(
        "acc-write", after, now=wrote_at, state=state
    )
    assert last_write == wrote_at


def test_window_slide_agent_append_still_counts_as_write():
    """Capture window sliding off old lines while appending still counts."""
    now = datetime(2026, 7, 28, 12, 30, 0, tzinfo=timezone.utc)
    state: dict = {}
    before = (
        "line A falls out of window next\n"
        "line B stays\n"
        "line C stays\n"
        "│ > \n"
    )
    after = (
        "line B stays\n"
        "line C stays\n"
        "line D brand new from agent\n"
        "│ > \n"
    )
    update_pane_activity("acc-slide", before, now=now, state=state)
    wrote_at = now + timedelta(seconds=1)
    last_write = update_pane_activity(
        "acc-slide", after, now=wrote_at, state=state
    )
    assert last_write == wrote_at


def test_scroll_only_keeps_done_phase_after_idle_seed():
    """DONE-eligible idle empty-prompt stays DONE across ordinary scroll.

    Drives the same path the monitor uses: update_pane_activity then
    resolve_lifecycle_phase / build_agent_status_entries with injectable capture.
    """
    now = datetime(2026, 7, 28, 15, 0, 0, tzinfo=timezone.utc)
    idle_started = now - timedelta(seconds=90)
    state = {
        "agents": {
            "tok-done": {
                "token": "tok-done",
                "kind": "claude",
                "feature_key": "fk-scroll",
                "active_turn": False,
                "started_at": idle_started.isoformat(),
                "ended_at": idle_started.isoformat(),
                "phrase_automation_note_id": "note-scroll",
            }
        }
    }
    registry = [
        {
            "id": "sess-scroll",
            "kind": "claude",
            "tmux_name": "acc-claude-scroll",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-scroll",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-scroll",
            },
        }
    ]
    at_bottom, scrolled = _realistic_sticky_prompt_scroll_pair()
    activity: dict = {}
    panes = {"acc-claude-scroll": at_bottom}

    # Seed activity from the bottom view (no last_write invented).
    entries = build_agent_status_entries(
        state,
        registry,
        now=now,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state=activity,
    )
    assert entries[0].phase == PHASE_DONE

    # Ordinary scroll: body near the box changes; phase must stay DONE.
    panes["acc-claude-scroll"] = scrolled
    later = now + timedelta(seconds=5)
    entries2 = build_agent_status_entries(
        state,
        registry,
        now=later,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state=activity,
    )
    assert entries2[0].phase == PHASE_DONE
    assert activity.get("acc-claude-scroll", {}).get("last_write_at") in (
        None,
        "",
    )


def test_scroll_down_return_to_bottom_does_not_refresh_last_write():
    """Return-to-live-bottom after scroll-up must not invent a write.

    Regression: trailing body lines reappear when scrolling back down; relative
    to the scrolled-up sample they look like an append, which flipped DONE→RUNNING.
    Session-seen body lines distinguish re-shown history from true agent output.
    """
    now = datetime(2026, 7, 28, 16, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()

    update_pane_activity("acc-roundtrip", at_bottom, now=now, state=state)
    t_up = now + timedelta(seconds=3)
    assert (
        update_pane_activity("acc-roundtrip", scrolled_up, now=t_up, state=state)
        is None
    )
    t_down = now + timedelta(seconds=6)
    last_write = update_pane_activity(
        "acc-roundtrip", at_bottom, now=t_down, state=state
    )
    assert last_write is None


def test_scroll_roundtrip_keeps_done_via_build_entries():
    """Monitor path: DONE → scroll up → scroll down still DONE, never RUNNING."""
    now = datetime(2026, 7, 28, 16, 30, 0, tzinfo=timezone.utc)
    idle_started = now - timedelta(seconds=90)
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "claude",
                "feature_key": "fk-rt",
                "active_turn": False,
                "started_at": idle_started.isoformat(),
                "ended_at": idle_started.isoformat(),
                "phrase_automation_note_id": "note-rt",
            }
        }
    }
    registry = [
        {
            "id": "sess-rt",
            "kind": "claude",
            "tmux_name": "acc-claude-rt",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-rt",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-rt",
            },
        }
    ]
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    activity: dict = {}
    panes = {"acc-claude-rt": at_bottom}

    def _tick(when: datetime) -> str:
        entries = build_agent_status_entries(
            state,
            registry,
            now=when,
            capture_pane=lambda name: panes.get(name, ""),
            tmux_has_session=lambda name: name in panes,
            activity_state=activity,
        )
        return entries[0].phase

    assert _tick(now) == PHASE_DONE
    panes["acc-claude-rt"] = scrolled_up
    assert _tick(now + timedelta(seconds=4)) == PHASE_DONE
    panes["acc-claude-rt"] = at_bottom
    assert _tick(now + timedelta(seconds=8)) == PHASE_DONE
    assert activity.get("acc-claude-rt", {}).get("last_write_at") in (None, "")


def test_agent_append_after_scroll_roundtrip_still_counts():
    """After browsing history, a genuine new agent line still refreshes last_write."""
    now = datetime(2026, 7, 28, 17, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    with_new = (
        "• Earlier turn summary about the scheduler design\n"
        "• Follow-up with the concrete file list\n"
        "• Latest agent reply near the bottom of the thread\n"
        "• brand new agent output after the user returned\n"
        "│ > \n"
    )

    update_pane_activity("acc-after", at_bottom, now=now, state=state)
    update_pane_activity(
        "acc-after", scrolled_up, now=now + timedelta(seconds=2), state=state
    )
    update_pane_activity(
        "acc-after", at_bottom, now=now + timedelta(seconds=4), state=state
    )
    wrote_at = now + timedelta(seconds=6)
    last_write = update_pane_activity(
        "acc-after", with_new, now=wrote_at, state=state
    )
    assert last_write == wrote_at
