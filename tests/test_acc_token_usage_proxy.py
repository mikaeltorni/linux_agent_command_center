"""Public-scan tests for Claude usage that only the pxpipe call log records."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_token_usage import collect_usage  # noqa: E402

STAMP = "2026-09-24T12:00:00Z"
LATER = "2026-09-24T12:05:00Z"
DAY = datetime.fromisoformat(STAMP.replace("Z", "+00:00")).astimezone().date().isoformat()


def _call(tokens: int, timestamp: str = STAMP, **changes) -> dict:
    """Build one proxy log row.

    Parameters: tokens - total split over the four counters; timestamp - ISO time; changes - overridden fields.
    Returns: the proxy event.
    """
    print(f"tokens={tokens} timestamp={timestamp} changes={changes}")
    result = {
        "ts": timestamp, "method": "POST", "path": "/v1/messages", "status": 200,
        "model": "claude-opus-5-6", "baseline_tokens": 999999,
        "input_tokens": 1, "output_tokens": 2, "cache_create_tokens": 3, "cache_read_tokens": tokens - 6,
        **changes,
    }
    print(result)
    return result


def _write(path: Path, rows: list) -> None:
    """Write JSON lines.

    Parameters: path - target file; rows - objects to encode.
    Returns: None.
    """
    print(f"path={path} rows={rows}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(None)


def _claude_total(home: Path) -> int:
    """Scan an isolated home and read the published Claude total.

    Parameters: home - isolated CLI history root.
    Returns: Claude tokens published for the fixture day.
    """
    print(f"home={home}")
    collect_usage(home, state_dir=home / "state")
    payload = json.loads((home / "state/daily_token_usage.json").read_text())
    result = payload["daily_by_harness"].get("claude", {}).get(DAY, 0)
    assert payload["daily"].get(DAY, 0) == result
    print(result)
    return result


def _transcript(home: Path, tokens: int) -> None:
    """Write one Claude transcript message.

    Parameters: home - isolated CLI history root; tokens - message usage.
    Returns: None.
    """
    print(f"home={home} tokens={tokens}")
    _write(home / ".claude/projects/p/s.jsonl", [{
        "timestamp": STAMP, "sessionId": "s", "cwd": str(home),
        "message": {"id": "m", "usage": {"input_tokens": tokens}},
    }])
    print(None)


@pytest.mark.parametrize("transcript, proxy, expected", [
    (100, [100, 40], 140),
    (100, [60], 100),
    (0, [70], 70),
    (100, [], 100),
])
def test_day_uses_most_complete_claude_record(tmp_path, transcript, proxy, expected):
    """Count calls absent from transcripts without counting shared calls twice.

    Parameters: tmp_path - isolated home; transcript - transcript tokens; proxy - logged call sizes; expected - day total.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} transcript={transcript} proxy={proxy} expected={expected}")
    _transcript(tmp_path, transcript)
    if proxy:
        _write(tmp_path / ".pxpipe/events.jsonl", [_call(size) for size in proxy])
    assert _claude_total(tmp_path) == expected
    assert _claude_total(tmp_path) == expected
    print(None)


@pytest.mark.parametrize("changes", [
    {"model": "gemini-3.6-flash"}, {"model": None}, {"status": 403},
    {"path": "/v1/messages/count_tokens"}, {"ts": "bad"},
])
def test_unrelated_proxy_rows_are_ignored(tmp_path, changes):
    """Ignore other providers, failed calls, and malformed rows.

    Parameters: tmp_path - isolated home; changes - fields making a row ineligible.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} changes={changes}")
    _write(tmp_path / ".pxpipe/events.jsonl", [[], _call(50, **changes), _call(20)])
    assert _claude_total(tmp_path) == 20, changes
    print(None)


def test_log_growth_partial_line_and_rotation(tmp_path):
    """Read appended calls once and retain totals when the log is replaced.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    log = tmp_path / ".pxpipe/events.jsonl"
    _write(log, [_call(50)])
    assert _claude_total(tmp_path) == 50
    row = json.dumps(_call(30, LATER))
    with log.open("a", encoding="utf-8") as output:
        output.write(row[:40])
    assert _claude_total(tmp_path) == 50
    with log.open("a", encoding="utf-8") as output:
        output.write(row[40:] + "\n")
    assert _claude_total(tmp_path) == 80
    log.unlink()
    assert _claude_total(tmp_path) == 80
    _write(log, [_call(30, LATER), _call(10, "2026-09-24T12:06:00Z")])
    assert _claude_total(tmp_path) == 90
    print(None)
