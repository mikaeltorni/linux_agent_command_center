"""Tests for the durable per-terminal work history.

Covers the fact the store exists for: a terminal restored after a reboot must
still know when its agent last worked, and the store must not write on every
monitor tick to know it.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_work_history import (
    WORK_HISTORY_FILENAME,
    WorkHistory,
    WorkRecord,
    load_work_history,
    resolve_last_worked_at,
)

NOW = datetime(2026, 9, 8, 23, 0, tzinfo=timezone.utc)
KEY = "acc-claude-07c90e0603b6"


def _history(tmp_path: Path, **kwargs) -> WorkHistory:
    """Return a store persisting inside a temporary state directory."""
    return WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME, **kwargs)


def test_run_end_is_remembered_and_written_immediately(tmp_path):
    history = _history(tmp_path)
    history.observe(KEY, working=True, now=NOW)
    assert history.flush(now=NOW) is True

    ended = NOW + timedelta(minutes=5)
    record = history.observe(KEY, working=False, now=ended)
    assert record.working_since is None
    assert record.last_worked_at == ended
    assert history.flush(now=ended) is True

    document = json.loads((tmp_path / WORK_HISTORY_FILENAME).read_text())
    assert document["sessions"][KEY]["last_worked_at"] == ended.isoformat()
    assert document["sessions"][KEY]["working_since"] == ""


def test_end_hook_instant_beats_the_observed_tick(tmp_path):
    """``active_completed_at`` is authoritative for when work stopped."""
    history = _history(tmp_path)
    history.observe(KEY, working=True, now=NOW)
    hook_end = NOW + timedelta(minutes=1)
    record = history.observe(
        KEY,
        working=False,
        turn_ended_at=hook_end,
        now=NOW + timedelta(minutes=9),
    )
    assert record.last_worked_at == hook_end


def test_turn_start_times_the_run_not_the_first_tick(tmp_path):
    history = _history(tmp_path)
    turn_start = NOW - timedelta(minutes=3)
    record = history.observe(
        KEY, working=True, turn_started_at=turn_start, now=NOW
    )
    assert record.working_since == turn_start

    later = history.observe(KEY, working=True, now=NOW + timedelta(seconds=6))
    assert later.working_since == turn_start, "a continuing run keeps its start"

    next_turn = NOW + timedelta(minutes=1)
    fresh = history.observe(
        KEY, working=True, turn_started_at=next_turn, now=next_turn
    )
    assert fresh.working_since == next_turn, "a new turn restarts the timer"


def test_continuing_run_coalesces_writes(tmp_path):
    """A busy fleet must not rewrite the store on every tick."""
    history = _history(tmp_path, flush_interval_seconds=60.0)
    history.observe(KEY, working=True, now=NOW)
    assert history.flush(now=NOW) is True

    tick = NOW + timedelta(seconds=6)
    history.observe(KEY, working=True, now=tick)
    assert history.flush(now=tick) is False, "6s later is not worth a write"

    due = NOW + timedelta(seconds=61)
    history.observe(KEY, working=True, now=due)
    assert history.flush(now=due) is True


def test_idle_tick_writes_nothing(tmp_path):
    history = _history(tmp_path)
    history.observe(KEY, working=False, now=NOW)
    assert history.flush(now=NOW) is False
    assert not (tmp_path / WORK_HISTORY_FILENAME).exists()


def test_history_survives_a_reboot(tmp_path):
    """A restored terminal reads its pre-reboot work instant back."""
    before = _history(tmp_path)
    worked = NOW - timedelta(days=2)
    before.observe(KEY, working=True, now=worked)
    before.observe(KEY, working=False, now=worked)
    before.flush(now=worked)

    after = WorkHistory.load(state_dir=tmp_path)
    record = after.get(KEY)
    assert record.working_since is None
    assert record.last_worked_at == worked
    assert resolve_last_worked_at(record) == worked


def test_load_tolerates_missing_and_corrupt_files(tmp_path):
    assert WorkHistory.load(state_dir=tmp_path).get(KEY) == WorkRecord()
    (tmp_path / WORK_HISTORY_FILENAME).write_text("{not json", encoding="utf-8")
    assert WorkHistory.load(state_dir=tmp_path).get(KEY) == WorkRecord()


def test_flush_prunes_terminals_past_retention(tmp_path):
    history = _history(tmp_path, retention_seconds=86400.0)
    ancient = NOW - timedelta(days=40)
    history.observe("acc-codex-old", working=True, now=ancient)
    history.observe("acc-codex-old", working=False, now=ancient)
    history.observe(KEY, working=True, now=NOW)
    history.observe(KEY, working=False, now=NOW)
    history.flush(now=NOW)

    sessions = json.loads((tmp_path / WORK_HISTORY_FILENAME).read_text())["sessions"]
    assert KEY in sessions
    assert "acc-codex-old" not in sessions


def test_blank_key_is_ignored(tmp_path):
    history = _history(tmp_path)
    assert history.observe("  ", working=True, now=NOW) == WorkRecord()
    assert history.flush(now=NOW) is False


def test_load_work_history_reuses_the_cached_store(tmp_path):
    first = load_work_history(state_dir=tmp_path)
    assert load_work_history(state_dir=tmp_path) is first
    first.observe(KEY, working=True, now=NOW)
    first.flush(now=NOW)
    assert load_work_history(state_dir=tmp_path) is first, "own writes stay cached"

    (tmp_path / WORK_HISTORY_FILENAME).write_text(
        json.dumps({"sessions": {}}), encoding="utf-8"
    )
    reloaded = load_work_history(state_dir=tmp_path)
    assert reloaded is not first, "a foreign rewrite is re-read"


@pytest.mark.parametrize("value", ["", "not-a-date", None])
def test_unparsable_instants_are_ignored(tmp_path, value):
    history = _history(tmp_path)
    record = history.observe(
        KEY, working=True, turn_started_at=value, turn_ended_at=value, now=NOW
    )
    assert record.working_since == NOW
