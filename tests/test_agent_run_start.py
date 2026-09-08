"""Tests for harness-neutral resolution of when an agent run started."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone

import agent_run_start as run_start
from agent_run_start import (
    list_acc_tmux_session_starts,
    parse_tmux_session_starts,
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


def test_tracker_start_wins_over_every_other_clock():
    """A tracked run reports the instant the harness itself recorded."""
    started = resolve_run_started_at(
        {"started_at": "2026-07-23T12:05:00+00:00"},
        {"last_opened_at": "2026-07-20T09:00:00+00:00"},
        tmux_name="acc-claude-1",
        tmux_starts={"acc-claude-1": _instant(0)},
    )

    assert started == _instant(5)


def test_registry_launch_answers_an_untracked_run():
    """A session ACC opened but the tracker never saw still times correctly."""
    started = resolve_run_started_at(
        {},
        {"last_opened_at": "2026-07-23T12:07:00+00:00"},
        tmux_name="acc-claude-1",
        tmux_starts={"acc-claude-1": _instant(0)},
    )

    assert started == _instant(7)


def test_a_resumed_session_times_from_this_launch_not_the_record():
    """Regression: reopened sessions showed the record's age ("2 days ago")."""
    started = resolve_run_started_at(
        {},
        {
            "created_at": "2026-07-21T09:00:00+00:00",
            "last_opened_at": "2026-07-23T12:07:00+00:00",
        },
        tmux_name="acc-claude-1",
    )

    assert started == _instant(7)


def test_a_stale_record_birthday_never_becomes_the_run_clock():
    """``created_at`` alone must not answer; the live tmux session does."""
    started = resolve_run_started_at(
        {},
        {"created_at": "2026-07-21T09:00:00+00:00"},
        tmux_name="acc-claude-1",
        tmux_starts={"acc-claude-1": _instant(3)},
    )

    assert started == _instant(3)


def test_tmux_creation_is_the_last_resort_clock():
    """A terminal with no tracker or registry start uses its own session age."""
    started = resolve_run_started_at(
        None, None, tmux_name="acc-claude-1", tmux_starts={"acc-claude-1": _instant(3)}
    )

    assert started == _instant(3)


def test_the_tmux_probe_runs_only_when_earlier_sources_fail():
    """Tracked runs must not fork tmux just to confirm a start they already know."""
    calls: list[int] = []

    def _probe() -> dict[str, datetime]:
        calls.append(1)
        return {"acc-claude-1": _instant(3)}

    tracked = resolve_run_started_at(
        {"started_at": "2026-07-23T12:05:00+00:00"},
        None,
        tmux_name="acc-claude-1",
        tmux_starts=_probe,
    )
    assert tracked == _instant(5)
    assert calls == []

    assert resolve_run_started_at(
        None, None, tmux_name="acc-claude-1", tmux_starts=_probe
    ) == _instant(3)
    assert calls == [1]


def test_an_unknown_start_stays_unknown():
    """No source may be replaced by a guessed 'now', which would fake a timer."""
    assert resolve_run_started_at({}, {}, tmux_name="acc-claude-1") is None
    assert resolve_run_started_at({"started_at": ""}, {"last_opened_at": None}) is None
    assert (
        resolve_run_started_at(None, None, tmux_name="acc-x", tmux_starts={}) is None
    )


def test_naive_recorded_starts_are_read_as_utc():
    """Older records without an offset must not shift the elapsed time."""
    started = resolve_run_started_at({"started_at": "2026-07-23T12:05:00"}, None)

    assert started == _instant(5)


def test_parsing_tmux_session_starts_keeps_only_acc_sessions():
    """The fallback clock covers ACC terminals, not unrelated tmux sessions."""
    raw = "acc-claude-1\t1784563200\nmy-shell\t1784563100\nacc-codex-2\t1784563260\n"

    starts = parse_tmux_session_starts(raw)

    assert sorted(starts) == ["acc-claude-1", "acc-codex-2"]
    assert starts["acc-claude-1"] == datetime.fromtimestamp(
        1784563200, tz=timezone.utc
    )


def test_parsing_skips_unusable_tmux_rows():
    """A malformed probe line is dropped instead of poisoning the mapping."""
    raw = "acc-claude-1\tnot-a-number\n\nacc-codex-2\n acc-claude-3\t1784563260 \n"

    starts = parse_tmux_session_starts(raw)

    assert starts == {
        "acc-claude-3": datetime.fromtimestamp(1784563260, tz=timezone.utc)
    }


def test_the_tmux_probe_reads_session_creation_times():
    """The probe asks tmux for every session's creation instant in one call."""
    seen: dict[str, object] = {}

    def _run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, "acc-claude-1\t1784563200\n", "")

    starts = list_acc_tmux_session_starts(run=_run)

    assert starts["acc-claude-1"] == datetime.fromtimestamp(
        1784563200, tz=timezone.utc
    )
    assert seen["cmd"][:2] == ["tmux", "list-sessions"]
    assert "#{session_created}" in seen["cmd"][-1]
    assert seen["kwargs"]["timeout"] == run_start.TMUX_TIMEOUT_SECONDS


def test_a_failing_tmux_probe_reports_no_starts():
    """A tmux-less machine degrades to 'unknown start', never to a crash."""

    def _boom(cmd, **kwargs):
        raise FileNotFoundError("tmux")

    assert list_acc_tmux_session_starts(run=_boom) == {}


def test_a_nonzero_tmux_probe_reports_no_starts():
    """No tmux server (exit 1) is a normal state, not a parse target."""

    def _no_server(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "no server running")

    assert list_acc_tmux_session_starts(run=_no_server) == {}


def test_only_live_phases_keep_the_run_clock_moving():
    """Finished, stopped, and interrupted runs must freeze, not keep counting."""
    assert run_phase_is_active(PHASE_RUNNING) is True
    assert run_phase_is_active(PHASE_ATTN) is True
    # A finished run keeps its final duration instead of counting forever.
    assert run_phase_is_active(PHASE_DRAFT) is False
    assert run_phase_is_active(PHASE_DONE) is False
    assert run_phase_is_active(STOPPED_RUN_PHASE) is False
    assert run_phase_is_active(INTERRUPTED_RUN_PHASE) is False
    assert run_phase_is_active("") is False
