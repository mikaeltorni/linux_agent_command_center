"""Tests for scripts/opencode_free_usage.py (OpenCode free-tier reading)."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import opencode_free_usage as ofu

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

    reading = ofu.compute_reading(db_path, now=NOW, cap=10)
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
    reading = ofu.compute_reading(db_path, now=NOW, cap=200)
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
    reading = ofu.compute_reading(db_path, now=NOW, cap=200)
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
    assert ofu.compute_reading(db_path, now=NOW, cap=200)["free_tier"] is True
    add_message(db_path, "ses_go", "assistant", NOW_MS - 9 * 3600 * 1000, assistant_payload())
    assert ofu.compute_reading(db_path, now=NOW, cap=200)["free_tier"] is False
    print(None)


def test_no_free_activity_is_not_free_tier(tmp_path: Path) -> None:
    """An empty database yields free_tier false and no reset.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    reading = ofu.compute_reading(db_path, now=NOW)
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
    reading = ofu.compute_reading(db_path, now=NOW)
    expected = int((reset_ms / 1000) + 86400)  # advanced one day
    while expected <= NOW:
        expected += 86400
    assert reading["resets_at"] == expected
    assert reading["free_tier"] is True
    print(None)


def test_publish_reading_writes_atomically(tmp_path: Path) -> None:
    """publish_reading writes the JSON file into the poller state dir.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    reading = {"free_tier": True, "checked_at": NOW, "requests_used": 1}
    target = ofu.publish_reading(reading, state_home=str(tmp_path))
    assert target == tmp_path / "agentic-cli-status" / "opencode_free.json"
    loaded = json.loads(target.read_text())
    assert loaded["free_tier"] is True
    assert not list((tmp_path / "agentic-cli-status").glob(".opencode_free.*"))
    print(None)


def test_main_json_prints_reading(tmp_path: Path, capsys) -> None:
    """main --json --db prints the reading and writes nothing.
    Parameters: tmp_path - pytest fixture; capsys - pytest capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db_path = make_db(tmp_path / "opencode.db")
    sid = "ses_free"
    add_session(db_path, sid, FREE_MODEL, NOW_MS - 1000)
    add_message(db_path, sid, "assistant", NOW_MS - 1000, assistant_payload(
        tokens={"input": 1, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    state_home = tmp_path / "state"
    status = ofu.main(["--json", "--db", str(db_path)])
    assert status == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{\n"):out.rindex("}") + 1])
    assert payload["free_tier"] is True
    assert not state_home.exists()
    print(None)


def test_format_tokens_and_reset() -> None:
    """Formatting helpers produce compact tokens and a local reset clock.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert ofu.format_tokens(950) == "950"
    assert ofu.format_tokens(14000) == "14k"
    assert ofu.format_tokens(2_800_000) == "2.8M"
    assert ofu.format_reset(None) == ""
    assert ofu.format_reset(NOW).endswith(tuple(f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30))) or ":" in ofu.format_reset(NOW)
    print(None)


def test_real_time_smoke_against_live_db_if_present() -> None:
    """Smoke: compute against the real DB when it exists; never fail offline.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    db_path = ofu.opencode_db_path()
    if not db_path.exists():
        print("skipped: no live opencode.db")
        return
    reading = ofu.compute_reading(db_path, now=time.time())
    assert reading["source"] == "opencode_free_local"
    assert 0.0 <= reading["used_percent"] <= 100.0
    assert reading["requests_cap"] >= 1
    print(None)
