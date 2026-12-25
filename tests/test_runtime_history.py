"""Verify the native readers of working time through their Python callers."""

import json
import os
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_runtime_history import collect_runtime_spans, source_spans, vibe_turn_spans

START = 1_790_000_000.0


def write_rows(path: Path, rows: list[dict]) -> Path:
    """Save records as JSON Lines.

    Parameters: path - destination; rows - records.
    Returns: the destination.
    """
    print(f"path={path} rows={len(rows)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    print(path)
    return path


def codex_turn(number: int) -> list[dict]:
    """Record one Codex turn of ten seconds.

    Parameters: number - position of the turn.
    Returns: its start and end records.
    """
    print(f"number={number}")
    result = [
        {"timestamp": START + number * 100 + offset, "type": "event_msg", "payload": {"type": event, "turn_id": f"t{number}"}}
        for offset, event in ((0, "task_started"), (10, "task_complete"))
    ]
    print(result)
    return result


def collect(home: Path, state: Path) -> list:
    """Collect periods in a separate process.

    Parameters: home - history root; state - tracker state folder.
    Returns: the periods.
    """
    print(f"home={home} state={state}")
    result = collect_runtime_spans(home, state)
    print(result)
    return result


def test_vibe_turn_excludes_answer_waits(tmp_path):
    """A wait ends when the agent continues; an open wait lasts to the end of the turn.

    Parameters: tmp_path - isolated journals.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    ask = {"kind": "user_input", "routing": {"turnId": "t"}}
    journal = write_rows(tmp_path / "1.jsonl", [
        {"type": "callback_registered", "payload": {**ask, "callback_id": "a", "routing": {"turnId": "t", "createdAt": START + 10.5}}},
        {"type": "callback_resolved", "payload": {"callback_id": "a"}},
        {"type": "core_input", "payload": {"input": {"determinism": {"time_unix_ms": (START + 20) * 1000}}}},
        {"type": "callback_registered", "payload": {**ask, "callback_id": "b", "routing": {"turnId": "t", "createdAt": START + 50}}},
    ])
    assert vibe_turn_spans("t", START, START + 60.25, [journal]) == [
        ("t", START, START + 10.5), ("t", START + 20, START + 50),
    ]
    assert vibe_turn_spans("other", START, START + 60.25, [journal]) == [("other", START, START + 60.25)]
    with pytest.raises(OSError):
        vibe_turn_spans("t", START, START + 1, [tmp_path / "missing"])
    print(None)


def test_missing_history_raises_os_error(tmp_path):
    """Callers of a single history can handle a file that disappeared.

    Parameters: tmp_path - empty folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    with pytest.raises(OSError):
        source_spans("claude", tmp_path / "missing.jsonl")
    print(None)


def test_deleted_and_damaged_histories_keep_their_periods(tmp_path):
    """Saved periods outlive their history, and the cache stays private.

    Parameters: tmp_path - isolated home and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home, state = tmp_path / "home", tmp_path / "state"
    rollout = write_rows(home / ".codex/sessions/rollout-a.jsonl", codex_turn(1))
    saved = home / ".vibe/logs/session/s/generations/1/projection-state.json"
    saved.parent.mkdir(parents=True)
    saved.write_text(json.dumps({"session_api": {"turn_outcomes": {"v": {"startedAt": START, "completedAt": START + 5}}}}))
    expected = [("codex", ("codex:t1", START + 100, START + 110)), ("vibe", ("vibe:v", START, START + 5))]
    assert collect_runtime_spans(home, state) == expected
    cache = state / "daily_agent_runtime_history.sqlite3"
    assert cache.stat().st_mode & 0o777 == 0o600
    rollout.unlink()
    saved.write_text("{")
    assert collect_runtime_spans(home, state) == expected
    print(None)


def test_cache_of_the_python_version_is_reused(tmp_path):
    """Rows saved before the upgrade are not scanned again.

    Parameters: tmp_path - isolated home and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home, state = tmp_path / "home", tmp_path / "state"
    path = write_rows(home / ".codex-api/sessions/rollout-a.jsonl", codex_turn(1))
    info = path.stat()
    signature = json.dumps([2, "api", [(info.st_ino, info.st_mtime_ns, info.st_size)]])
    state.mkdir()
    with sqlite3.connect(state / "daily_agent_runtime_history.sqlite3") as db:
        db.execute("CREATE TABLE source (path TEXT PRIMARY KEY, signature TEXT, kind TEXT, spans TEXT)")
        db.execute("INSERT INTO source VALUES (?, ?, 'api', ?)", (str(path), signature, json.dumps([["kept", 1.0, 2.0]])))
    assert collect_runtime_spans(home, state) == [("api", ("kept", 1.0, 2.0))]
    print(None)


def test_processes_share_the_cache(tmp_path):
    """Processes that scan at the same time all get every period and save it once.

    Parameters: tmp_path - isolated home and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home, state = tmp_path / "home", tmp_path / "state"
    for number in range(40):
        write_rows(home / f".codex/sessions/rollout-{number:02}.jsonl", codex_turn(number))
    expected = [("codex", (f"codex:t{n}", START + n * 100, START + n * 100 + 10)) for n in range(40)]
    with ProcessPoolExecutor(4) as pool:
        results = [job.result(timeout=60) for job in [pool.submit(collect, home, state) for _ in range(12)]]
    assert results == [expected] * 12
    with sqlite3.connect(state / "daily_agent_runtime_history.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM source").fetchone() == (40,)
    print(os.getpid())
