"""scripts/acc_token_usage.py — merge2 slice.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import vibe_admin_usage




def _daily_from_projects(by_project: dict[str, dict[str, int]]) -> dict[str, int]:
    """Sum every project into workspace-level daily totals."""
    totals: dict[str, int] = {}
    for days in by_project.values():
        for day, amount in days.items():
            if amount > 0:
                totals[day] = totals.get(day, 0) + amount
    return totals


def _local_noon_timestamp(day: str) -> float:
    """Return the Unix timestamp of local noon on an ISO calendar day.

    Daily aggregates are anchored mid-day so ``calendar_day`` maps them back
    to the same local day regardless of timezone offset.

    Args:
        day: ISO local date string such as ``2026-11-25``.

    Returns:
        Epoch seconds at 12:00 local time on that day.
    """
    return datetime.fromisoformat(f"{day}T12:00:00").timestamp()


def _vibe_admin_increments(
    base: Path,
) -> tuple[dict[str, Any], tuple[TokenIncrement, ...]]:
    """Read the cached Vibe admin daily tokens and convert them to increments.

    The scrape itself runs periodically from the activity publisher (see
    ``acc_activity_stats``); this read-only path only loads the cached state so
    the fast token scan never blocks on the network. The noon-anchored daily
    totals feed only the retained daily/total graph — never the live rate
    stream, which the local journal owns (see ``_vibe_session_increments``) —
    so an hourly rate window never mixes a full-day total with live deltas.

    Args:
        base: ACC tracker state directory holding ``vibe_admin_usage.json``.

    Returns:
        ``(state, increments)`` where increments carry harness ``vibe``, one
        per cached local day, anchored at local noon.
    """
    if not vibe_admin_usage.scraping_enabled():
        return {}, tuple()
    state = vibe_admin_usage.load_state(base)
    identifier = f"{vibe_admin_usage.VIBE_SOURCE_PREFIX}{vibe_admin_usage.workspace_id()}"
    increments = tuple(
        TokenIncrement(
            timestamp=_local_noon_timestamp(day),
            tokens=amount,
            harness="vibe",
            project="",
            source=identifier,
            processed_tokens=amount,
        )
        for day, amount in sorted(vibe_admin_usage.daily_map(state).items())
    )
    return state, increments
