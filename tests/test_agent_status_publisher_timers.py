"""test_agent_status_publisher checks: timers scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_codex_timer_follows_hooks_through_pane_phase_changes(tmp_path):
    """A Codex spinner cannot reset or resurrect a turn's hook-owned clock."""
    now = _now()
    started = now - timedelta(minutes=8)
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "feature_key": "codex-feature",
        "active_turn": True,
        "active_started_at": started.isoformat(),
    }
    state = {"agents": {"codex-run": agent}}
    registry = [{
        "id": "codex-session",
        "kind": "codex",
        "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "codex-feature"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    quiet_pane = "Earlier output\n› drafted follow-up\n"

    def entries(at, pane):
        return build_agent_status_entries(
            state, registry, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, work_history=history,
            activity_state={}, tmux_session_starts=lambda: {},
        )

    first = entries(now, quiet_pane)[0]
    assert first.phase == PHASE_RUNNING
    assert first.run_started_at == started
    assert history.get("acc-codex-run").working_since == started

    agent["active_turn"] = False
    agent["active_completed_at"] = (now + timedelta(seconds=30)).isoformat()
    finished = entries(now + timedelta(seconds=30), "• Working (30s · esc to interrupt)\n› \n")[0]
    assert finished.run_started_at is None
    assert history.get("acc-codex-run").working_since is None


def test_codex_footer_progress_restores_terminal_and_summary_clocks(tmp_path):
    """A progressing footer times a run after a confirmed start with a missing timestamp.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = _now()
    tracked = {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": "",
    }
    scan = {"token": "scan-run", "kind": "codex", "feature_key": "fk", "discovered": True}
    state = {"agents": {"codex-run": tracked, "scan-run": scan}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk", "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-run"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}

    def sample(at, seconds):
        """Check the public task clock behavior.

        Parameters: at - UTC observation time; seconds - footer elapsed seconds.
        Returns: public status result.
        """
        print(f"at={at} seconds={seconds}")
        entries = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )
        result = entries[0]
        print(result)
        return result

    first = sample(now, 17)
    assert first.key == "codex-run"
    assert first.run_started_at == now

    second_at = now + timedelta(seconds=6)
    second = sample(second_at, 23)
    assert second.run_started_at == now - timedelta(seconds=17)
    row = build_status_snapshot([second], now=second_at)["entries"][0]
    assert activity_ages_for_entries([row])["note-run"].text(second_at.timestamp()) == "0:23"
    payload = build_model_status_payload([row], registry, now=second_at)
    agent = payload["providers"][0]["agents"][0]
    assert format_agent_phase_label(agent, now=second_at) == "0:23"

    # The monitor can sample twice inside one footer-clock second. Keep the
    # proven run start stable until that counter has had time to advance again.
    third_at = second_at + timedelta(milliseconds=500)
    third = sample(third_at, 23)
    assert third.run_started_at == second.run_started_at
    assert activity_ages_for_entries([third.as_dict(now=third_at)])["note-run"].text(
        third_at.timestamp()
    ) == "0:23"

    frozen = sample(second_at + timedelta(seconds=16), 23)
    assert frozen.run_started_at == second.run_started_at
    print(None)


def test_codex_resumed_turn_without_start_hook_uses_its_working_counter(tmp_path):
    """A resumed turn replaces its provisional clock with the advancing counter.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = _now()
    state = {"agents": {"codex-run": {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": "",
        # The rate-limit stop was recorded, but the resumed console counter
        # continues from the same turn and predates that stop timestamp.
        "active_completed_at": (now - timedelta(seconds=10)).isoformat(),
    }}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}

    def sample(at, seconds):
        """Check the public task clock behavior.

        Parameters: at - UTC observation time; seconds - footer elapsed seconds.
        Returns: public status result.
        """
        print(f"at={at} seconds={seconds}")
        result = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )[0]
        print(result)
        return result

    assert sample(now, 17).run_started_at == now
    second_at = now + timedelta(seconds=6)
    resumed = sample(second_at, 23)
    assert resumed.phase == PHASE_RUNNING
    assert resumed.run_started_at == now - timedelta(seconds=17)
    row = build_status_snapshot([resumed], now=second_at)["entries"][0]
    payload = build_model_status_payload([row], registry, now=second_at)
    assert format_agent_phase_label(payload["providers"][0]["agents"][0], now=second_at) == "0:23"
    print(None)


def test_codex_finished_turn_does_not_restart_from_stale_footer(tmp_path):
    """Keep a completed turn idle through arbitrarily old spinner frames.

    Parameters: tmp_path - isolated work-history directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    completed = now - timedelta(seconds=6)
    state = {"agents": {"codex-run": {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": False, "active_started_at": (now - timedelta(seconds=36)).isoformat(),
        "active_completed_at": completed.isoformat(),
    }}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}
    for at in (now, now + timedelta(seconds=6), now + timedelta(seconds=90)):
        entry = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: "• Working (30s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )[0]
        assert entry.phase == PHASE_DONE
        assert entry.run_started_at is None
    print(None)


def test_a_registry_only_session_invents_no_run_clock(monkeypatch, tmp_path):
    """Regression: opening a terminal started a timer for a run nobody ran.

    The session's own age (tmux creation, ``created_at``, ``last_opened_at``)
    times the *terminal*, not a run, so it may never answer the run clock.
    """
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-orphan",
            "kind": "claude",
            "tmux_name": "acc-claude-orphan",
            "created_at": (now - timedelta(days=2)).isoformat(),
            "last_opened_at": (now - timedelta(minutes=7)).isoformat(),
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-orphan",
            },
        }
    ]

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda name: "",
        tmux_has_session=lambda name: name == "acc-claude-orphan",
        activity_state={},
    )

    assert entries[0].run_started_at is None
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_started_at"] == ""
    assert row["run_active"] is False


def test_a_finished_run_publishes_a_frozen_clock():
    """DONE keeps the start so consumers can show a final duration, not a timer."""
    started = _now() - timedelta(minutes=30)
    entry = AgentStatusEntry(
        key="session-done",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-claude-done",
        note_id="note-done",
        run_started_at=started,
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["run_started_at"] == started.isoformat()
    assert row["run_active"] is False


def test_a_session_without_a_known_start_publishes_no_run_clock():
    """An unknown start stays empty so no consumer invents an elapsed time."""
    entry = AgentStatusEntry(
        key="session-x",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-claude-x",
        note_id="note-x",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["run_started_at"] == ""
    assert row["run_active"] is False


def test_outline_label_shows_the_run_timer_while_the_run_is_live(monkeypatch):
    """The terminal label times the live run instead of the checkout's age."""
    started = _now() - timedelta(minutes=12, seconds=34)
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    # Files untouched for two days: the old label read "2d ago" on a fresh run.
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int((_now() - timedelta(days=2)).timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-live",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-claude-live",
        note_id="note-live",
        project_path="/repo/wt",
        run_started_at=started,
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)
    ages = syncer.sync.call_args.kwargs["activity_ages"]

    assert ages["note-live"].running is True
    assert ages["note-live"].text(_now().timestamp()) == "12:34"


def test_outline_label_returns_to_the_file_age_when_the_run_ends(monkeypatch):
    """A finished run stops ticking and reports when the files last changed."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int((_now() - timedelta(days=2)).timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-done",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-claude-done",
        note_id="note-done",
        project_path="/repo/wt",
        # A long-lived session, so the file change stays the newer instant.
        run_started_at=_now() - timedelta(days=3),
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)
    ages = syncer.sync.call_args.kwargs["activity_ages"]

    assert ages["note-done"].running is False
    assert ages["note-done"].text(_now().timestamp()) == "2d ago"
