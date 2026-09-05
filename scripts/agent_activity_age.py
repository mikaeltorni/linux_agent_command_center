"""Grey "last activity" age tokens for ACC agent terminals and instance data.

The notes UI (phrase_automation) already shows every in-progress note's
``5m ago`` age in grey beside the row, and this module renders that same token
for agent terminals. The instant it measures is the instance's **file-change**
time (``last_change_at``: newest dirty file mtime, else the HEAD commit of the
session's worktree) because "when was this terminal last opened or redrawn"
(``last_activity_at``) makes an untouched checkout look fresh. The published
activity instant remains the fallback for a session with no readable
worktree.

This module owns that one rendering:

  - ``format_duration_compact`` / ``format_activity_ago`` reproduce the notes
    app's compact ``5s`` / ``1m`` / ``3h`` / ``4d`` ladder verbatim, so a
    terminal and its note never disagree by a unit.
  - ``ActivityAgeBanner`` is the tiny record the X11 frame helper receives: an
    absolute instant plus the grey text color. The helper re-renders the token
    from that instant on its own poll, exactly like the rate-limit countdown,
    so the tracker never has to push a line per second.
  - ``activity_ages_for_entries`` turns published status rows into that map,
    keyed by the same outline id the rate-limit banners use.

Kept dependency-free (stdlib only, no phrase_automation imports, no logger):
the outline helper runs under system Python and imports this module directly,
and the callers that own real decisions log around it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

# Grey used by the notes app for its trailing "last edited N ago" token
# (``AGE_TEXT_COLOR = "#7d828c"`` in ``src/overlay/notes_display.py``). Reusing
# that exact value keeps the terminal token reading as the same metadata.
ACTIVITY_AGE_RGB = (0x7D, 0x82, 0x8C)


def format_duration_compact(seconds: int) -> str:
    """Return a compact duration token such as ``5s``, ``1m``, ``3h``, or ``4d``.

    Mirrors ``phrase_automation``'s ``agent_monitor.last_activity`` ladder so
    both surfaces round identically.

    Args:
        seconds: Non-negative elapsed seconds.

    Returns:
        The smallest human unit at or above one minute/hour/day thresholds.
    """
    elapsed = max(int(seconds), 0)
    if elapsed < 60:
        return f"{elapsed}s"
    minutes = elapsed // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    return f"{days}d"


def format_activity_ago(seconds: int) -> str:
    """Return the ``5m ago`` token for an elapsed duration.

    Args:
        seconds: Non-negative seconds since the last known activity.

    Returns:
        Compact elapsed text such as ``5s ago`` or ``3h ago``.
    """
    return f"{format_duration_compact(seconds)} ago"


def activity_age_text(since: int, now: float | None = None) -> str:
    """Render the grey age token for an absolute activity instant.

    This is the helper-side renderer: the X11 process holds only ``since`` and
    recomputes the token as its poll advances, so the label ticks without any
    traffic from the tracker.

    Args:
        since: Last-activity moment in epoch seconds; ``0``/negative means the
            instant is unknown.
        now: Optional epoch-seconds override (tests / helper clock).

    Returns:
        ``"5m ago"``, or ``""`` when no usable instant is known so callers can
        omit the label entirely.
    """
    if not since or int(since) <= 0:
        return ""
    moment = time.time() if now is None else float(now)
    return format_activity_ago(int(max(moment - int(since), 0)))


def parse_activity_epoch(value: Any) -> int:
    """Return epoch seconds for a published ``last_activity_at`` value.

    Snapshot rows carry an ISO-8601 UTC string, while in-process callers may
    still hold a ``datetime`` or a raw epoch number.

    Args:
        value: ISO-8601 text, ``datetime``, epoch number, or ``None``.

    Returns:
        Epoch seconds, or ``0`` when the value is missing or unparsable.
    """
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return int(moment.astimezone(timezone.utc).timestamp())
    if isinstance(value, (int, float)):
        return int(max(value, 0))
    text = str(value).strip()
    if not text:
        return 0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.astimezone(timezone.utc).timestamp())


@dataclass(frozen=True)
class ActivityAgeBanner:
    """One grey age label pinned to a terminal's top-right corner.

    Attributes:
        since: Last-activity instant in epoch seconds. The helper ticks the
            rendered ``N ago`` text from it locally.
        rgb: Text color; grey metadata by default.
    """

    since: int
    rgb: tuple[int, int, int] = ACTIVITY_AGE_RGB

    def text(self, now: float | None = None) -> str:
        """Return the rendered ``5m ago`` token for this instant."""
        return activity_age_text(self.since, now)

    def fingerprint(self) -> str:
        """Return the stable render identity used to skip redundant writes."""
        r, g, b = self.rgb
        return f"{int(self.since)}|{r:02x}{g:02x}{b:02x}"


def activity_ages_for_entries(entries: Any) -> dict[str, ActivityAgeBanner]:
    """Map published status rows to their grey top-right age label.

    The worktree's own file-change instant wins over terminal activity: it is
    what "how long ago was this instance edited" actually means.

    Args:
        entries: Published agent status rows (dict-like) carrying
            ``last_change_at`` (preferred), ``last_activity_at`` (fallback),
            and an outline id (``note_id`` or ``tmux_name``).

    Returns:
        Mapping of outline id to its age label. Rows without a usable id or
        instant are simply absent, so those terminals show no label.
    """
    ages: dict[str, ActivityAgeBanner] = {}
    for entry in entries or ():
        if not isinstance(entry, Mapping):
            continue
        outline_id = str(entry.get("note_id") or entry.get("tmux_name") or "").strip()
        if not outline_id:
            continue
        since = parse_activity_epoch(entry.get("last_change_at"))
        if since <= 0:
            since = parse_activity_epoch(entry.get("last_activity_at"))
        if since <= 0:
            continue
        ages[outline_id] = ActivityAgeBanner(since=since)
    return ages
