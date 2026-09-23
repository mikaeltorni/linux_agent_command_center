"""Tests for harness-neutral resolution of when an agent run started."""

from __future__ import annotations

from datetime import datetime, timezone

from agent_run_start import (
    parse_iso_instant,
    resolve_run_started_at,
    run_phase_is_active,
)
from agent_phase_resolve import (
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_RUNNING,
)
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE


def _instant(minute: int) -> datetime:
    return datetime(2026, 7, 23, 12, minute, 0, tzinfo=timezone.utc)


def test_the_turn_in_flight_answers_the_run_clock():
    """A tracked turn times from the instant the turn-start hook recorded."""
    started = resolve_run_started_at(
        {
            "active_turn": True,
            "active_started_at": "2026-07-23T12:05:00+00:00",
            "started_at": "2026-07-20T09:00:00+00:00",
        }
    )

    assert started == _instant(5)


def test_codex_run_clock_never_restarts_from_monitor_work_history():
    """Only Codex's turn lifecycle may establish a run start."""
    agent = {"kind": "codex", "active_turn": False, "active_started_at": _instant(5).isoformat()}
    assert resolve_run_started_at(agent, working_since=_instant(9)) is None
    agent["active_turn"] = True
    assert resolve_run_started_at(agent, working_since=_instant(9)) == _instant(5)


def test_the_session_start_never_becomes_the_run_clock():
    """Regression: session-level clocks timed the terminal, not a run.

    ``started_at`` (agent process), ``last_opened_at`` and ``created_at``
    (registry) all survive a reboot, so using them showed a "2 days ago" timer
    on terminals whose agent had not worked at all.
    """
    assert (
        resolve_run_started_at(
            {
                "active_turn": False,
                "started_at": "2026-07-21T09:00:00+00:00",
                "last_opened_at": "2026-07-23T12:07:00+00:00",
                "created_at": "2026-07-21T09:00:00+00:00",
            }
        )
        is None
    )


def test_a_finished_turn_stops_answering_the_run_clock():
    """Once the turn ends the tracker start must not restart a timer."""
    assert (
        resolve_run_started_at(
            {
                "active_turn": False,
                "active_started_at": "2026-07-23T12:05:00+00:00",
                "active_completed_at": "2026-07-23T12:09:00+00:00",
            }
        )
        is None
    )


def test_the_monitors_own_working_streak_times_an_untracked_turn():
    """A harness the turn hooks never covered still gets a real run clock."""
    started = resolve_run_started_at(
        {"active_turn": False},
        working_since=_instant(3),
    )

    assert started == _instant(3)


def test_a_tracked_turn_outranks_the_observed_streak():
    """The harness's own instant is exact; the monitor's is an observation."""
    started = resolve_run_started_at(
        {"active_turn": True, "active_started_at": "2026-07-23T12:05:00+00:00"},
        working_since=_instant(3),
    )

    assert started == _instant(5)


def test_the_caller_may_override_the_recorded_turn_flag():
    """Callers that already resolved liveness pass it instead of re-reading it."""
    agent = {"active_turn": False, "active_started_at": "2026-07-23T12:05:00+00:00"}

    assert resolve_run_started_at(agent, active_turn=True) == _instant(5)
    assert (
        resolve_run_started_at(
            {"active_turn": True, "active_started_at": "2026-07-23T12:05:00+00:00"},
            active_turn=False,
        )
        is None
    )


def test_an_unknown_start_stays_unknown():
    """No source may be replaced by a guessed 'now', which would fake a timer."""
    assert resolve_run_started_at(None) is None
    assert resolve_run_started_at({}) is None
    assert resolve_run_started_at({"active_turn": True, "active_started_at": ""}) is None


def test_naive_recorded_starts_are_read_as_utc():
    """Older records without an offset must not shift the elapsed time."""
    started = resolve_run_started_at(
        {"active_turn": True, "active_started_at": "2026-07-23T12:05:00"}
    )

    assert started == _instant(5)


def test_working_since_is_normalized_to_utc():
    """A naive or local-zone streak start must not skew the published clock."""
    naive = datetime(2026, 7, 23, 12, 3, 0)

    assert resolve_run_started_at({}, working_since=naive) == _instant(3)


def test_parsing_timestamps_rejects_junk_instead_of_raising():
    """A corrupt record degrades to 'unknown start', never to a crash."""
    assert parse_iso_instant("not-a-timestamp") is None
    assert parse_iso_instant(None) is None
    assert parse_iso_instant("") is None
    assert parse_iso_instant(_instant(5)) == _instant(5)


def test_only_live_phases_keep_the_run_clock_moving():
    """Finished, stopped, and interrupted runs must freeze, not keep counting."""
    assert run_phase_is_active(PHASE_RUNNING) is True
    # An agent waiting on the human is not working: no ticking clock.
    assert run_phase_is_active(PHASE_ATTN) is False
    # A finished run keeps its final duration instead of counting forever.
    assert run_phase_is_active(PHASE_DRAFT) is False
    assert run_phase_is_active(PHASE_DONE) is False
    assert run_phase_is_active(STOPPED_RUN_PHASE) is False
    assert run_phase_is_active(INTERRUPTED_RUN_PHASE) is False
    assert run_phase_is_active("") is False
