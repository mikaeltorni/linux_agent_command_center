#!/usr/bin/env python3
"""Estimate OpenCode free-tier usage from the local ``opencode.db`` and publish it.

When no OpenCode Go subscription is active, OpenCode serves free models
(``providerID`` ``opencode``, model ids ending in ``-free``) under a DAILY
(24-hour) request limit — not the paid Go 5-hour rolling window (paid Go
allows 20% of the per-model monthly allowance in any 5 hours, 50% weekly,
100% monthly). The TUI prints "You've used today's free messages. They reset
at …"; the reset epoch is stored locally on every ``provider.free-limit``
error as ``retryAfterMs`` added to the message time.

This module reads ``~/.local/share/opencode/opencode.db`` read-only and writes
a small JSON reading to the taskbar poller's state dir
(``~/.local/state/agentic-cli-status/opencode_free.json``), which the
``agentic-cli-status`` poller embeds as ``clis.opencode_free``. Reading the
database locally never sends a prompt, so it can never consume plan quota.

The percentage shown on the taskbar is the share of the daily request cap
still left, estimated from today's and yesterday's sessions: the free limit
counts requests, so "~tokens left" scales the remaining requests by the
previous window's tokens-per-request average.

Components:
  - ``compute_reading``: pure DB -> reading dict (today/yesterday windows).
  - ``publish_reading``: atomic write of the reading into the poller state dir.
  - ``main``: standalone CLI (``--json`` prints, ``--watch`` loops).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# OpenCode stores free models under providerID "opencode" with model ids
# ending in "-free"; the paid subscription uses providerID "opencode-go".
FREE_PROVIDER_ID = "opencode"
PAID_GO_PROVIDER_ID = "opencode-go"
FREE_MODEL_LIKE = "%-free"

# The free tier's window is daily (24h). The 5h rolling window belongs to the
# paid Go plan and is reported by the opencode_go collector instead.
WINDOW_SECONDS = 24 * 3600
WINDOW_KIND = "daily-24h"
WINDOW_LABEL = "24h"

# Published free-tier cap: the Go page FAQ stated 200 requests/day until it
# was removed in Oct 2026; override with OPENCODE_FREE_DAILY_REQUEST_CAP.
DEFAULT_DAILY_REQUEST_CAP = 200

# How far back a paid-Go session counts as "subscription active".
PAID_ACTIVE_WINDOW_SECONDS = 6 * 3600
# Free-limit errors older than this no longer pin the daily reset time.
RESET_MEMORY_SECONDS = 7 * 24 * 3600

READING_FILENAME = "opencode_free.json"
POLLER_STATE_DIR_NAME = "agentic-cli-status"


def opencode_db_path(data_home: str | None = None) -> Path:
    """Resolve the local OpenCode v2 database path.
    Parameters: data_home - XDG_DATA_HOME override; defaults to the real one.
    Returns: ``<data_home>/opencode/opencode.db``.
    """
    print(f"data_home={data_home}")
    base = data_home or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    result = Path(base) / "opencode" / "opencode.db"
    print(result)
    return result


def poller_state_dir(state_home: str | None = None) -> Path:
    """Resolve the taskbar poller's state directory.
    Parameters: state_home - XDG_STATE_HOME override; defaults to the real one.
    Returns: ``<state_home>/agentic-cli-status``.
    """
    print(f"state_home={state_home}")
    base = state_home or os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    result = Path(base) / POLLER_STATE_DIR_NAME
    print(result)
    return result


def reading_path(state_home: str | None = None) -> Path:
    """Resolve the published reading file path.
    Parameters: state_home - XDG_STATE_HOME override; defaults to the real one.
    Returns: ``<poller state dir>/opencode_free.json``.
    """
    print(f"state_home={state_home}")
    result = poller_state_dir(state_home) / READING_FILENAME
    print(result)
    return result


def daily_request_cap() -> int:
    """Read the configured daily request cap.
    Parameters: none.
    Returns: OPENCODE_FREE_DAILY_REQUEST_CAP when a positive integer, else 200.
    """
    print("parameters=none")
    raw = os.environ.get("OPENCODE_FREE_DAILY_REQUEST_CAP", "").strip()
    try:
        value = int(raw)
    except ValueError:
        value = 0
    result = value if value > 0 else DEFAULT_DAILY_REQUEST_CAP
    print(result)
    return result


def format_tokens(amount: float) -> str:
    """Format a token count compactly.
    Parameters: amount - token count.
    Returns: e.g. ``2.8M``, ``520k`` or ``950``.
    """
    print(f"amount={amount}")
    value = max(0, int(amount))
    if value < 1000:
        result = str(value)
    else:
        scaled = float(value)
        for suffix in ("k", "M", "B", "T"):
            scaled /= 1000.0
            if scaled < 1000 or suffix == "T":
                result = f"{scaled:.1f}".rstrip("0").rstrip(".") + suffix
                break
    print(result)
    return result


def format_reset(epoch: float | None) -> str:
    """Format a reset epoch in local time.
    Parameters: epoch - reset epoch seconds or None.
    Returns: ``Sat 14:40`` style local clock, or an empty string.
    """
    print(f"epoch={epoch}")
    result = ""
    if epoch and epoch > 0:
        result = datetime.fromtimestamp(epoch).astimezone().strftime("%a %H:%M")
    print(result)
    return result


def _connect_ro(path: Path) -> sqlite3.Connection:
    """Open the OpenCode database read-only without creating it.
    Parameters: path - database file path.
    Returns: sqlite3 connection in read-only URI mode.
    """
    print(f"path={path}")
    result = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    print("connection=open")
    return result


_FREE_MODEL_FILTER = (
    "json_extract(s.model,'$.providerID')='" + FREE_PROVIDER_ID + "' "
    "AND json_extract(s.model,'$.id') LIKE '" + FREE_MODEL_LIKE + "'"
)


def _paid_go_active(db: sqlite3.Connection, now_ms: int) -> bool:
    """Detect recent paid OpenCode Go usage.
    Parameters: db - read-only database; now_ms - current time in milliseconds.
    Returns: True when an opencode-go session was created in the last 6 hours.
    """
    print(f"now_ms={now_ms}")
    row = db.execute(
        "SELECT 1 FROM session_v2 s WHERE json_extract(s.model,'$.providerID')=? "
        "AND s.time_created > ? LIMIT 1",
        (PAID_GO_PROVIDER_ID, now_ms - PAID_ACTIVE_WINDOW_SECONDS * 1000),
    ).fetchone()
    result = row is not None
    print(result)
    return result


def _free_limit_reset(db: sqlite3.Connection, now_s: float) -> float | None:
    """Recover the daily reset epoch from stored free-limit errors.
    Parameters: db - read-only database; now_s - current epoch seconds.
    Returns: the reset epoch (advanced to the next future occurrence), or None.
    """
    print(f"now_s={now_s}")
    rows = db.execute(
        "SELECT sm.time_created, json_extract(sm.data,'$.error.retryAfterMs') "
        "FROM session_message sm "
        "WHERE json_extract(sm.data,'$.error.type')='provider.free-limit' "
        "AND sm.time_created > ?",
        (int((now_s - RESET_MEMORY_SECONDS) * 1000),),
    ).fetchall()
    implied = [tc + ra for tc, ra in rows if ra and ra > 0]
    result = None
    if implied:
        reset = max(implied) / 1000.0
        # The reset repeats daily at the same wall-clock boundary; advance a
        # passed reset to its next future occurrence.
        while reset <= now_s:
            reset += WINDOW_SECONDS
        result = reset
    print(result)
    return result


def _window_counts(
    db: sqlite3.Connection, start_ms: int, end_ms: int
) -> tuple[int, int, list[str]]:
    """Count free-tier requests and sum tokens inside one window.
    Parameters: db - read-only database; start_ms/end_ms - window bounds in ms.
    Returns: (requests, tokens, free model ids) for assistant messages in the window.
    """
    print(f"start_ms={start_ms} end_ms={end_ms}")
    requests = db.execute(
        "SELECT COUNT(*) FROM session_message sm JOIN session_v2 s ON s.id=sm.session_id "
        "WHERE sm.type='assistant' AND " + _FREE_MODEL_FILTER +
        " AND sm.time_created >= ? AND sm.time_created < ? "
        "AND json_extract(sm.data,'$.error.type') IS NULL",
        (start_ms, end_ms),
    ).fetchone()[0]
    tokens = db.execute(
        "SELECT COALESCE(SUM(COALESCE(json_extract(sm.data,'$.tokens.input'),0)"
        "+COALESCE(json_extract(sm.data,'$.tokens.output'),0)"
        "+COALESCE(json_extract(sm.data,'$.tokens.reasoning'),0)),0) "
        "FROM session_message sm JOIN session_v2 s ON s.id=sm.session_id "
        "WHERE sm.type='assistant' AND " + _FREE_MODEL_FILTER +
        " AND sm.time_created >= ? AND sm.time_created < ? "
        "AND json_extract(sm.data,'$.error.type') IS NULL",
        (start_ms, end_ms),
    ).fetchone()[0]
    models = [
        row[0]
        for row in db.execute(
            "SELECT DISTINCT json_extract(s.model,'$.id') FROM session_v2 s "
            "WHERE " + _FREE_MODEL_FILTER + " AND s.time_created >= ? AND s.time_created < ? "
            "ORDER BY 1",
            (start_ms, end_ms),
        ).fetchall()
        if row[0]
    ]
    result = (int(requests or 0), int(tokens or 0), models)
    print(result)
    return result


def _free_is_current(db: sqlite3.Connection) -> bool:
    """Detect whether the free tier is the last OpenCode provider that worked.
    Idle days keep the free tier; only a later successful paid Go reply ends it.
    Parameters: db - read-only database.
    Returns: True when free activity exists and no paid Go reply succeeded after it.
    """
    print("db=open")
    free_at = db.execute(
        "SELECT MAX(sm.time_created) FROM session_message sm "
        "JOIN session_v2 s ON s.id=sm.session_id "
        "WHERE sm.type='assistant' AND ((" + _FREE_MODEL_FILTER + ") "
        "OR json_extract(sm.data,'$.error.type')='provider.free-limit')",
    ).fetchone()[0]
    paid_at = db.execute(
        "SELECT MAX(sm.time_created) FROM session_message sm "
        "JOIN session_v2 s ON s.id=sm.session_id "
        "WHERE sm.type='assistant' AND json_extract(s.model,'$.providerID')=? "
        "AND json_extract(sm.data,'$.error.type') IS NULL",
        (PAID_GO_PROVIDER_ID,),
    ).fetchone()[0]
    result = free_at is not None and (paid_at is None or free_at > paid_at)
    print(result)
    return result


def compute_reading(
    db_path: Path | None = None,
    *,
    now: float | None = None,
    cap: int | None = None,
) -> dict[str, Any]:
    """Compute the free-tier reading from the local OpenCode database.
    Parameters: db_path - database override (tests); now - epoch seconds override; cap - request cap override.
    Returns: the reading dict written to opencode_free.json.
    """
    now_s = time.time() if now is None else float(now)
    print(f"db_path={db_path} now={now_s} cap={cap}")
    now_ms = int(now_s * 1000)
    cap = daily_request_cap() if cap is None else int(cap)
    path = db_path or opencode_db_path()
    db = _connect_ro(path)
    try:
        paid_go_active = _paid_go_active(db, now_ms)
        resets_at = _free_limit_reset(db, now_s)
        free_tier = _free_is_current(db) and not paid_go_active
        if resets_at is not None and resets_at > now_s:
            window_end_ms = int(resets_at * 1000)
        else:
            window_end_ms = now_ms
        window_start_ms = window_end_ms - WINDOW_SECONDS * 1000
        requests_used, tokens_today, models = _window_counts(db, window_start_ms, window_end_ms)
        requests_yesterday, tokens_yesterday, _ = _window_counts(
            db, window_start_ms - WINDOW_SECONDS * 1000, window_start_ms
        )
    finally:
        db.close()
    remaining = max(0, cap - requests_used)
    if requests_yesterday > 0:
        avg_tokens = tokens_yesterday / requests_yesterday
    elif requests_used > 0:
        avg_tokens = tokens_today / requests_used
    else:
        avg_tokens = 0.0
    tokens_left_estimate = int(round(remaining * avg_tokens))
    used_percent = min(100.0, max(0.0, requests_used / cap * 100.0)) if cap > 0 else 0.0
    detail_lines = [
        "window: 24h daily (free tier) — the 5h rolling window belongs to paid OpenCode Go",
        f"requests: {requests_used}/{cap} used in the current window",
        f"tokens: {format_tokens(tokens_today)} this window, "
        f"{format_tokens(tokens_yesterday)} previous window",
        f"~{format_tokens(tokens_left_estimate)} tokens left (estimated from the previous window)",
    ]
    if resets_at is not None:
        detail_lines.append(f"resets at {format_reset(resets_at)}")
    if models:
        detail_lines.append("models: " + ", ".join(models))
    reading: dict[str, Any] = {
        "source": "opencode_free_local",
        "checked_at": now_s,
        "free_tier": free_tier,
        "paid_go_active": paid_go_active,
        "window_kind": WINDOW_KIND,
        "window_label": WINDOW_LABEL,
        "requests_cap": cap,
        "requests_used": requests_used,
        "requests_yesterday": requests_yesterday,
        "used_percent": used_percent,
        "tokens_today": tokens_today,
        "tokens_yesterday": tokens_yesterday,
        "tokens_left_estimate": tokens_left_estimate,
        "resets_at": int(resets_at) if resets_at is not None else None,
        "models": models,
        "detail_lines": detail_lines,
    }
    print(json.dumps(reading, sort_keys=True))
    return reading


def publish_reading(
    reading: dict[str, Any], *, state_home: str | None = None
) -> Path:
    """Atomically write the reading into the poller's state dir.
    Parameters: reading - compute_reading result; state_home - XDG_STATE_HOME override.
    Returns: the path written.
    """
    print(f"reading_keys={sorted(reading)} state_home={state_home}")
    target = reading_path(state_home)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".opencode_free.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(reading, handle)
            handle.write("\n")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(target)
    return target


def main(argv: list[str] | None = None) -> int:
    """Run once (publish + print) or watch with --watch.
    Parameters: argv - CLI arguments.
    Returns: exit status 0 on success.
    """
    print(f"argv={argv}")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the reading instead of writing it")
    parser.add_argument("--db", type=Path, default=None, help="override the opencode.db path")
    parser.add_argument("--state-home", default=None, help="override XDG_STATE_HOME for the reading file")
    parser.add_argument("--watch", action="store_true", help="keep republishing")
    parser.add_argument("--interval", type=float, default=15.0, help="watch interval seconds")
    args = parser.parse_args(argv)
    while True:
        reading = compute_reading(args.db)
        if args.json:
            print(json.dumps(reading, indent=2))
        else:
            publish_reading(reading, state_home=args.state_home)
            print(f"published {reading_path(args.state_home)}")
        if not args.watch:
            break
        time.sleep(max(1.0, args.interval))
    print(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
