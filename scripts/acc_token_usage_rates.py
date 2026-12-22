"""scripts/acc_token_usage.py — rates slice.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from acc_logging_utils import get_logger, log_call




def tokens_in_window(
    increments: Sequence[TokenIncrement],
    *,
    now: float,
    window_seconds: float,
    harness: str | None = None,
) -> int:
    """Return the reported tokens whose timestamps fall in ``(now - window, now]``.

    Args:
        increments: Timestamped deltas from :func:`scan_token_increments`.
        now: Window end as Unix epoch seconds.
        window_seconds: Window length in seconds; this helper returns counts, not rates.
        harness: When set, only this harness is summed.

    Returns:
        Non-negative token count. Zero when nothing fell in the window.
    """
    start = now - window_seconds
    total = 0
    for item in increments:
        if harness is not None and item.harness != harness:
            continue
        if start < item.timestamp <= now and item.tokens > 0:
            total += item.tokens
    return total


def harness_rates(
    increments: Sequence[TokenIncrement],
    *,
    now: datetime,
    window_seconds: float = 60.0,
    harnesses: Iterable[tuple[str, str]] = DEFAULT_RATE_HARNESSES,
) -> list[dict[str, object]]:
    """Build per-harness rate rows for the model-status payload.

    CLI usage often arrives once per response, so a one-second count produces
    completion-sized spikes. Publish the rolling minute count divided by 60
    as tok/s by default. Minute/hour fields remain reported token counts.
    A harness without any counters is ``None``; an empty window is zero.

    Args:
        increments: Timestamped deltas.
        now: Window end.
        window_seconds: Positive finite averaging interval for ``tokens_per_second``.
        harnesses: ``(kind, label)`` pairs to emit, in display order.

    Returns:
        JSON-ready rows with ``kind``, ``label``, ``tokens_per_second``,
        ``tokens_per_minute``, and ``tokens_per_hour``.

    Raises:
        ValueError: When the averaging interval is not positive and finite.
    """
    if not math.isfinite(window_seconds) or window_seconds <= 0:
        raise ValueError("Rate window must be positive finite seconds")
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_ts = now.timestamp()
    known = {item.harness for item in increments}
    rows: list[dict[str, object]] = []
    for kind, label in harnesses:
        if kind not in known:
            per_second: float | None = None
            per_minute: int | None = None
            per_hour: int | None = None
        else:
            per_second = tokens_in_window(
                increments, now=now_ts, window_seconds=window_seconds, harness=kind
            ) / window_seconds
            per_minute = tokens_in_window(
                increments, now=now_ts, window_seconds=60.0, harness=kind
            )
            per_hour = tokens_in_window(
                increments, now=now_ts, window_seconds=3600.0, harness=kind
            )
        rows.append(
            {
                "kind": kind,
                "label": label,
                "tokens_per_second": per_second,
                "tokens_per_minute": per_minute,
                "tokens_per_hour": per_hour,
            }
        )
    return rows


def harness_has_minute_activity(row: dict[str, object]) -> bool:
    """True when a published harness row reported tokens in the last minute."""
    value = row.get("tokens_per_minute")
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def active_harness_rates(rows: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """Keep harness rows that have tokens-per-minute activity.

    Idle 0 tok/s rows and missing counters are omitted from the status menu
    and ``model-status`` plain text. Hour-only totals stay in the JSON payload.
    """
    return [row for row in rows if harness_has_minute_activity(row)]


@log_call(logger)
def build_published_harness_rates(
    home: Path | None = None,
    now: datetime | None = None,
    state_dir: Path | None = None,
) -> list[dict[str, object]]:
    """Scan CLI histories, publish daily totals, and return tok/s rows.

    Args:
        home: CLI history root; defaults via :func:`resolve_usage_home`.
        now: Window end; defaults to UTC now.
        state_dir: Tracker state directory for the daily document PA reads.

    Returns:
        Harness rate rows including ``tokens_per_second``.
    """
    reference = now or datetime.now(timezone.utc)
    snapshot = collect_usage(home, state_dir=state_dir)
    rows = harness_rates(snapshot.increments, now=reference)
    logger.debug(
        "harness rates built home=%s rows=%s known=%s daily_days=%s",
        home,
        len(rows),
        sum(1 for row in rows if row["tokens_per_second"] is not None),
        len(snapshot.daily),
    )
    return rows
