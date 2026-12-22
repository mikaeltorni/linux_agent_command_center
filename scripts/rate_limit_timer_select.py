"""scripts/rate_limit_timer.py — select slice.
"""
from __future__ import annotations

from typing import Any, Mapping




def select_window(
    windows: Any, now: float
) -> tuple[Mapping[str, Any], int] | None:
    """Pick the single window a terminal banner should count down to.

    An exhausted window always wins — that is the limit the operator is
    actually blocked on. Otherwise the soonest upcoming reset among the 5h and
    weekly windows is used, falling back to daily/monthly windows for CLIs that
    publish nothing else.

    Args:
        windows: Poller ``windows`` list for one CLI.
        now: Current epoch seconds.

    Returns:
        ``(window, percent_left)`` for the chosen window, or None when no
        window carries a usable future reset.
    """
    if not isinstance(windows, (list, tuple)):
        return None
    candidates: list[tuple[int, int, float, Mapping[str, Any], int]] = []
    for window in windows:
        if not isinstance(window, Mapping):
            continue
        label = str(window.get("label") or "")
        if label in PRIMARY_LABELS:
            rank = 0
        elif label in FALLBACK_LABELS:
            rank = 1
        else:
            continue
        try:
            resets_at = float(window.get("resets_at"))
        except (TypeError, ValueError):
            continue
        if resets_at <= now:
            # Rolled over: fully available again, and its old reset moment is
            # meaningless as a countdown.
            continue
        left = percent_left(window, now)
        candidates.append((rank, 0 if left == 0 else 1, resets_at, window, left))
    if not candidates:
        return None
    # Exhausted first, then the soonest reset, with primary labels preferred.
    best = min(candidates, key=lambda item: (item[1], item[0], item[2]))
    return best[3], best[4]


def credit_blocked(credits: object) -> bool:
    """Whether a snapshot's credit state is what is blocking the account.

    Args:
        credits: The poller's ``credits`` object for one login, or None.

    Returns:
        True while Codex is refusing turns for credit reasons.
    """
    return isinstance(credits, Mapping) and bool(credits.get("blocked"))


def credit_prefix(credits: object) -> str:
    """Return the banner text for a credit block (no countdown follows it).

    Args:
        credits: The poller's ``credits`` object for one login.

    Returns:
        Static banner text such as ``team credits out``.
    """
    reached = ""
    if isinstance(credits, Mapping):
        reached = str(credits.get("reached_type") or "").strip()
    phrase = (
        "team credits out"
        if reached == "workspace_member_credits_depleted"
        else "credits out"
    )
    return phrase


def instance_entry(entry: Mapping[str, Any], instance: object) -> Mapping[str, Any]:
    """Narrow a poller CLI entry to one account instance's own limits.

    Only Codex publishes ``instances``; every other CLI has a single login and
    is returned unchanged. An unknown or missing instance id falls back to the
    top-level entry, which the poller fills from the *selected* instance — the
    same thing a terminal without an explicit account pin actually runs on.

    Args:
        entry: One ``clis.<id>`` object from the poller document.
        instance: Account instance id from the terminal's launch env, or None.

    Returns:
        The matching instance row, or ``entry`` when there is no split to make.
    """
    rows = entry.get("instances")
    if not isinstance(rows, (list, tuple)) or not rows:
        return entry
    try:
        wanted = int(str(instance).strip())
    except (TypeError, ValueError):
        wanted = 0
    if wanted:
        for row in rows:
            if isinstance(row, Mapping) and _instance_id(row) == wanted:
                return row
    for row in rows:
        if isinstance(row, Mapping) and row.get("selected"):
            return row
    return entry
