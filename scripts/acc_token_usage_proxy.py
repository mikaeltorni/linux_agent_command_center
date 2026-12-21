"""scripts/acc_token_usage.py — pxpipe proxy slice.

Claude Code omits side calls from its transcripts and deletes old transcripts.
The pxpipe call log records every proxied response, so it fills those gaps.
"""
from __future__ import annotations

import json
from pathlib import Path

PROXY_STATE_FILENAME = "pxpipe_token_usage.json"
PROXY_COUNTERS = ("input_tokens", "output_tokens", "cache_create_tokens", "cache_read_tokens")


def _proxy_claude_call(line: bytes) -> tuple[float, int] | None:
    """Parse one successful Claude response from the proxy log.

    Parameters: line - one complete JSON log line.
    Returns: epoch timestamp and processed tokens, or None for other rows.
    """
    print(f"line bytes={len(line)}")
    result = None
    try:
        event = json.loads(line)
    except ValueError:
        event = None
    if (
        isinstance(event, dict)
        and event.get("path") == "/v1/messages"
        and event.get("status") == 200
        and str(event.get("model") or "").startswith("claude")
    ):
        timestamp = parse_timestamp(event.get("ts"))
        amount = sum(value for key in PROXY_COUNTERS if type(value := event.get(key)) is int and value > 0)
        if timestamp is not None and amount > 0:
            result = (timestamp, amount)
    print(result)
    return result


def _proxy_claude_daily(log: Path, state_path: Path) -> dict[str, int]:
    """Add newly logged Claude calls to the retained proxy totals.

    Parameters: log - pxpipe events file; state_path - retained offset and daily totals.
    Returns: processed Claude tokens by local day, kept after log rotation.
    """
    print(f"log={log} state_path={state_path}")
    state = _read_json_object(state_path)
    days = dict(state.get("days") or {})
    last = float(state.get("last") or 0)
    offset = int(state.get("offset") or 0)
    # The first row carries a timestamp, so it identifies the log generation.
    head = str(state.get("head") or "")
    cutoff = 0.0
    try:
        with log.open("rb") as source:
            first = source.readline().decode("utf-8", "replace")
            size = source.seek(0, 2)
            if first != head or size < offset:
                offset, cutoff = 0, last
            source.seek(offset)
            for line in source:
                if not line.endswith(b"\n"):
                    break
                offset += len(line)
                call = _proxy_claude_call(line)
                if call is None or call[0] <= cutoff:
                    continue
                day = calendar_day(call[0])
                days[day] = days.get(day, 0) + call[1]
                last = max(last, call[0])
            head = first if first.endswith("\n") else ""
    except FileNotFoundError:
        pass
    except OSError as error:
        logger.warning("Cannot read proxy usage %s: %s", log, error)
    updated = {"head": head, "offset": offset, "last": last, "days": days}
    if updated != state:
        _write_json_object(state_path, updated)
    print(days)
    return days


def _proxy_residual(proxy: dict[str, int], recorded: dict[str, int]) -> dict[str, int]:
    """Find proxied usage beyond what the transcripts already cover.

    Parameters: proxy - logged tokens by day; recorded - transcript tokens by day.
    Returns: positive per-day differences, so shared calls count once.
    """
    print(f"proxy={proxy} recorded={recorded}")
    result = {day: amount - recorded.get(day, 0) for day, amount in proxy.items() if amount > recorded.get(day, 0)}
    print(result)
    return result
