"""Tests for the usage command of acc-opencode-free."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

from rust_tools import tool_path

NOW = 1_800_000_000.0  # fixed reference epoch (seconds)
NOW_MS = int(NOW * 1000)
DAY_MS = 24 * 3600 * 1000

SCHEMA = """
CREATE TABLE session_v2 (
  id TEXT PRIMARY KEY, project_id TEXT, workspace_id TEXT, parent_id TEXT,
  fork_session_id TEXT, fork_boundary TEXT, slug TEXT, directory TEXT, path TEXT,
  title TEXT, version TEXT, share_url TEXT, summary_additions INTEGER,
  summary_deletions INTEGER, summary_files INTEGER, summary_diffs TEXT,
  metadata TEXT, cost REAL, tokens_input INTEGER, tokens_output INTEGER,
  tokens_reasoning INTEGER, tokens_cache_read INTEGER, tokens_cache_write INTEGER,
  revert TEXT, permission TEXT, agent TEXT, model TEXT, time_created INTEGER,
  time_updated INTEGER, time_compacting INTEGER, time_archived INTEGER,
  time_suspended INTEGER, resume_attempts INTEGER, time_idle INTEGER,
  time_viewed INTEGER, idle_outcome TEXT, time_busy INTEGER
);
CREATE TABLE session_message (
  id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER,
  time_created INTEGER, time_updated INTEGER, data TEXT
);
"""

FREE_MODEL = json.dumps({"id": "deepseek-v4.1-flash-free", "providerID": "opencode"})
GO_MODEL = json.dumps({"id": "glm-5.2", "providerID": "opencode-go"})


def run(*words: object, cap: int = 200) -> subprocess.CompletedProcess[str]:
    """Run the native program.
    Parameters: words - its arguments; cap - daily request limit.
    Returns: the finished process.
    """
    print(f"words={words} cap={cap}")
    result = subprocess.run([str(tool_path("acc-opencode-free")), *map(str, words)], capture_output=True, text=True,
                            env={**os.environ, "OPENCODE_FREE_DAILY_REQUEST_CAP": str(cap)}, timeout=20)
    print(result.returncode)
    return result


def compute_reading(db_path: Path, *, now: float, cap: int = 200) -> dict:
    """Read the usage through the public command.
    Parameters: db_path - database; now - epoch seconds; cap - daily request limit.
    Returns: the reading.
    """
    print(f"db_path={db_path} now={now} cap={cap}")
    result = json.loads(run("usage", "--json", "--db", db_path, "--now", now, cap=cap).stdout)
    print(result)
    return result


def make_db(path: Path) -> Path:
    """Create a minimal opencode.db fixture file.
    Parameters: path - target database file.
    Returns: the path.
    """
    print(f"path={path}")
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.commit()
    db.close()
    print(path)
    return path


def add_session(db_path: Path, sid: str, model_json: str, created_ms: int) -> None:
    """Insert one session row.
    Parameters: db_path - fixture db; sid - session id; model_json - model column JSON; created_ms - creation ms.
    Returns: None.
    """
    print(f"sid={sid} created_ms={created_ms}")
    db = sqlite3.connect(db_path)
    db.execute(
        "INSERT INTO session_v2 (id, model, time_created, cost, tokens_input,"
        " tokens_output, tokens_reasoning) VALUES (?, ?, ?, 0, 0, 0, 0)",
        (sid, model_json, created_ms),
    )
    db.commit()
    db.close()
    print(None)


def add_message(db_path: Path, sid: str, mtype: str, created_ms: int, data: dict) -> None:
    """Insert one session_message row.
    Parameters: db_path - fixture db; sid - session id; mtype - message type; created_ms - ms; data - JSON payload dict.
    Returns: None.
    """
    print(f"sid={sid} mtype={mtype} created_ms={created_ms}")
    db = sqlite3.connect(db_path)
    db.execute(
        "INSERT INTO session_message (id, session_id, type, seq, time_created, data)"
        " VALUES (?, ?, ?, 1, ?, ?)",
        (f"msg_{sid}_{created_ms}", sid, mtype, created_ms, json.dumps(data)),
    )
    db.commit()
    db.close()
    print(None)


def assistant_payload(tokens: dict | None = None, error: dict | None = None) -> dict:
    """Build an assistant message payload.
    Parameters: tokens - optional tokens object; error - optional error object.
    Returns: payload dict.
    """
    print(f"tokens={tokens} error={error}")
    payload: dict = {"time": {"created": 0}}
    if tokens is not None:
        payload["tokens"] = tokens
        payload["cost"] = 0
    if error is not None:
        payload["error"] = error
        payload["finish"] = "error"
    print(payload)
    return payload


def test_free_tier_reading_uses_retry_after_reset_and_estimates_tokens(tmp_path: Path) -> None:
    """Free limit error pins the daily reset; usage and estimate derive from windows.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    # Current window: [NOW-1h .. NOW+23h]; a free-limit error 30 min ago with
    # retryAfterMs pointing 1h ahead pins resets_at = NOW+30min... use 23h ahead.
    reset_ms = int((NOW + 3600) * 1000)
    error_at_ms = NOW_MS - 30 * 60 * 1000
    sid = "ses_free1"
    add_session(db_path, sid, FREE_MODEL, NOW_MS - 2 * 3600 * 1000)
    # 3 successful requests in the current window (tokens 1000 each).
    for i in range(3):
        add_message(db_path, sid, "assistant", NOW_MS - 3600 * 1000 + i, assistant_payload(
            tokens={"input": 600, "output": 300, "reasoning": 100, "cache": {"read": 0, "write": 0}}))
    # The free-limit error itself (does not count as a request).
    add_message(db_path, sid, "assistant", error_at_ms, assistant_payload(error={
        "type": "provider.free-limit", "status": 429,
        "retryAfterMs": reset_ms - error_at_ms,
        "message": "Free usage limit reached."}))
    # Previous window: 4 requests, 8000 tokens total.
    sid2 = "ses_free0"
    add_session(db_path, sid2, FREE_MODEL, NOW_MS - DAY_MS - 3600 * 1000)
    for i in range(4):
        add_message(db_path, sid2, "assistant", NOW_MS - DAY_MS - 1800 * 1000 + i, assistant_payload(
            tokens={"input": 1500, "output": 400, "reasoning": 100, "cache": {"read": 0, "write": 0}}))

    reading = compute_reading(db_path, now=NOW, cap=10)
    assert reading["free_tier"] is True
    assert reading["paid_go_active"] is False
    assert reading["window_kind"] == "daily-24h"
    assert reading["resets_at"] == int(NOW + 3600)
    assert reading["requests_used"] == 3
    assert reading["requests_yesterday"] == 4
    assert reading["tokens_today"] == 3000
    assert reading["tokens_yesterday"] == 8000
    assert reading["used_percent"] == 30.0
    # remaining 7 requests * (8000/4) = 14000 estimated tokens left.
    assert reading["tokens_left_estimate"] == 14000
    assert any("24h daily" in line and "5h" in line for line in reading["detail_lines"])
    assert any("requests: 3/10" in line for line in reading["detail_lines"])
    assert any("~14k tokens left" in line for line in reading["detail_lines"])
    assert reading["models"] == ["deepseek-v4.1-flash-free"]
    print(None)


def test_paid_go_active_marks_not_free_tier(tmp_path: Path) -> None:
    """A recent opencode-go session suppresses free-tier detection.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    add_session(db_path, "ses_go", GO_MODEL, NOW_MS - 3600 * 1000)
    add_message(db_path, "ses_go", "assistant", NOW_MS - 3600 * 1000, assistant_payload(
        tokens={"input": 10, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    sid = "ses_free"
    add_session(db_path, sid, FREE_MODEL, NOW_MS - 7200 * 1000)
    add_message(db_path, sid, "assistant", NOW_MS - 7000 * 1000, assistant_payload(
        tokens={"input": 10, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    reading = compute_reading(db_path, now=NOW, cap=200)
    assert reading["paid_go_active"] is True
    assert reading["free_tier"] is False
    print(None)


def test_idle_day_keeps_free_tier(tmp_path: Path) -> None:
    """An idle day keeps the free tier with an unused current window.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    idle_since = NOW_MS - 34 * 3600 * 1000
    add_session(db_path, "ses_go", GO_MODEL, NOW_MS - 30 * DAY_MS)
    add_message(db_path, "ses_go", "assistant", NOW_MS - 30 * DAY_MS, assistant_payload())
    add_session(db_path, "ses_free", FREE_MODEL, idle_since)
    add_message(db_path, "ses_free", "assistant", idle_since, assistant_payload())
    reading = compute_reading(db_path, now=NOW, cap=200)
    assert reading["free_tier"] is True
    assert reading["requests_used"] == 0
    assert reading["used_percent"] == 0.0
    print(None)


def test_later_paid_success_ends_free_tier(tmp_path: Path) -> None:
    """Only a successful later paid Go reply replaces the free tier.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    add_session(db_path, "ses_free", FREE_MODEL, NOW_MS - 20 * 3600 * 1000)
    add_message(db_path, "ses_free", "assistant", NOW_MS - 20 * 3600 * 1000, assistant_payload())
    add_session(db_path, "ses_go", GO_MODEL, NOW_MS - 10 * 3600 * 1000)
    add_message(db_path, "ses_go", "assistant", NOW_MS - 10 * 3600 * 1000,
                assistant_payload(error={"type": "provider.auth"}))
    assert compute_reading(db_path, now=NOW, cap=200)["free_tier"] is True
    add_message(db_path, "ses_go", "assistant", NOW_MS - 9 * 3600 * 1000, assistant_payload())
    assert compute_reading(db_path, now=NOW, cap=200)["free_tier"] is False
    print(None)


def test_no_free_activity_is_not_free_tier(tmp_path: Path) -> None:
    """An empty database yields free_tier false and no reset.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    reading = compute_reading(db_path, now=NOW)
    assert reading["free_tier"] is False
    assert reading["resets_at"] is None
    assert reading["requests_used"] == 0
    assert reading["used_percent"] == 0.0
    print(None)


def test_reset_advances_daily_past_occurrence(tmp_path: Path) -> None:
    """A reset that already passed advances by whole days to the next one.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    sid = "ses_free"
    add_session(db_path, sid, FREE_MODEL, NOW_MS - 3 * DAY_MS)
    error_at_ms = NOW_MS - 2 * DAY_MS
    reset_ms = error_at_ms + 3600 * 1000  # reset was yesterday+1h -> already passed
    add_message(db_path, sid, "assistant", error_at_ms, assistant_payload(error={
        "type": "provider.free-limit", "status": 429, "retryAfterMs": 3600 * 1000,
        "message": "Free usage limit reached."}))
    # Recent activity keeps the account on the free tier.
    add_message(db_path, sid, "assistant", NOW_MS - 60 * 1000, assistant_payload(
        tokens={"input": 5, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    reading = compute_reading(db_path, now=NOW)
    expected = int((reset_ms / 1000) + 86400)  # advanced one day
    while expected <= NOW:
        expected += 86400
    assert reading["resets_at"] == expected
    assert reading["free_tier"] is True
    print(None)


def test_publishes_the_reading_and_prints_json(tmp_path: Path) -> None:
    """Publishing leaves one private file; --json writes nothing.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    add_session(db_path, "ses_free", FREE_MODEL, NOW_MS - 1000)
    add_message(db_path, "ses_free", "assistant", NOW_MS - 1000, assistant_payload(
        tokens={"input": 14000, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    state = tmp_path / "state"
    reading = compute_reading(db_path, now=NOW, cap=200)
    assert not state.exists()
    result = run("usage", "--db", db_path, "--state-home", state, "--now", NOW)
    target = state / "agentic-cli-status/opencode_free.json"
    assert result.returncode == 0 and str(target) in result.stdout
    assert json.loads(target.read_text()) == reading
    assert [path.name for path in target.parent.iterdir()] == [target.name]
    assert target.stat().st_mode & 0o777 == 0o600
    assert any("14k this window" in line for line in reading["detail_lines"])
    print(None)


def test_reports_a_missing_database_and_wrong_arguments(tmp_path: Path) -> None:
    """A failed reading keeps the published file; wrong options are refused.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    result = run("usage", "--db", tmp_path / "none.db", "--state-home", tmp_path / "state")
    assert result.returncode == 1 and "none.db" in result.stderr
    assert list(tmp_path.iterdir()) == []
    for words in (["usage", "--dry-run"], ["continue", "--json"], ["usage", "--db"], ["usage", "--now", "soon"],
                  ["usage", "--json=yes"], ["other"]):
        assert run(*words).returncode == 2, words
    print(None)


def test_reset_is_named_in_local_time(tmp_path: Path) -> None:
    """The reset shows its local weekday and time.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    add_session(db_path, "ses_free", FREE_MODEL, NOW_MS)
    add_message(db_path, "ses_free", "assistant", NOW_MS - 1000, assistant_payload(
        error={"type": "provider.free-limit", "retryAfterMs": 3600 * 1000 + 1000}))
    lines = compute_reading(db_path, now=NOW, cap=200)["detail_lines"]
    assert "resets at " + datetime.fromtimestamp(NOW + 3600).strftime("%a %H:%M") in lines
    print(None)
