"""Grey "last activity" age tokens for ACC agent terminals and instance data.

The notes UI (phrase_automation) already shows every in-progress note's row
metadata, and this module renders the same tokens for agent terminals. Which
token a terminal gets depends on whether its run is live:

  - **A live run shows its running time** — the ticking ``12:34`` clock, timed
    from the published ``run_started_at``, exactly like the notes row. A
    terminal that just started must read as seconds old, not as the age of the
    checkout it happens to sit in.
  - **Any other run shows the grey "last worked" age** — ``4d ago`` from the
    newest of ``last_worked_at`` (when this terminal's agent last worked, kept
    in the durable work history) and ``last_change_at`` (newest dirty file
    mtime, else the worktree's HEAD commit), because for a finished run "when
    did anything last happen on this instance" is the useful fact.
    ``last_activity_at`` is the fallback for a session with no readable
    worktree. A terminal that has *never* been seen working is never allowed to
    age past its own start — its ``run_started_at`` when a run is in flight,
    else the ``session_started_at`` its tmux session was created at: a session
    opened ten minutes ago on a checkout nobody touched for three days is ten
    minutes old, not three days old, and windows restored after a reboot must
    not report the checkout's overnight mtime as their last activity. Once
    the agent has worked, that instant wins outright — a session restored after
    a reboot reports the two-day-old work, not the restore.

Publishing only the *instants* keeps both labels ticking locally: the file-age
label was reading ``2d ago`` on brand-new terminals precisely because the
checkout's age was the only instant a live run had.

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

import re
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Mapping

# Grey used by the notes app for its trailing "last edited N ago" token
# (``AGE_TEXT_COLOR = "#7d828c"`` in ``src/overlay/notes_display.py``). Reusing
# that exact value keeps the terminal token reading as the same metadata.
ACTIVITY_AGE_RGB = (0x7D, 0x82, 0x8C)

# Only these palette values can reach the desktop's CSS and AGE protocol.
# The first nine entries map to Alt+1..Alt+9 in the rename editors; entries
# beyond the ninth (currently "performance") have no Alt+number hotkey.
TASK_COLORS = {
    "feature": "4ade80", "bugfix": "f87171", "docs": "60a5fa",
    "query": "22d3ee", "config": "fbbf24", "refactor": "c084fc",
    "test": "f472b6", "prompt": "2dd4bf", "other": "cbd5e1",
    "performance": "38bdf8",
}

# Yellow the notes app paints on a RUNNING badge
# (``AGENT_PHASE_BADGE_COLORS["RUNNING"] = "e6c200"`` in
# ``src/overlay/notes_display.py``). The running terminal wears the same value,
# so an active run reads as active on both surfaces.
RUN_TIMER_RGB = (0xE6, 0xC2, 0x00)

# Purple the notes app paints on the run timer of a goal-driven run
# (``AGENT_PHASE_BADGE_COLORS["GOAL"] = "a855f7"``, keyed by
# ``agent_monitor.status_prefix.GOAL_TIMER_PHASE_KEY``). A terminal pursuing a
# ``/goal`` swaps its yellow timer for this purple, so "the agent is chasing a
# goal" reads the same on the terminal as it does in the notes menu.
GOAL_TIMER_RGB = (0xA8, 0x55, 0xF7)
QUEUED_RESET_RGB = (0xB5, 0xD7, 0x47)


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


def format_run_timer(seconds: int) -> str:
    """Return a clock-style run timer such as ``0:07``, ``12:34``, or ``2:05:09``.

    Mirrors ``phrase_automation``'s ``agent_monitor.last_activity.format_run_timer``
    so a terminal and its note never show different elapsed text for one run. A
    clock also reads as live — it visibly ticks every second — which keeps it
    distinct from the compact ``5m ago`` token shown for finished runs.

    Args:
        seconds: Non-negative elapsed seconds since the run started.

    Returns:
        ``M:SS`` below one hour, otherwise ``H:MM:SS``.
    """
    elapsed = max(int(seconds), 0)
    minutes, secs = divmod(elapsed, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def run_timer_text(since: int, now: float | None = None) -> str:
    """Render the ticking run timer for an absolute run-start instant.

    The helper-side counterpart of :func:`activity_age_text`: the X11 process
    holds only ``since`` and recomputes the clock on its own poll.

    Args:
        since: Run start in epoch seconds; ``0``/negative means unknown.
        now: Optional epoch-seconds override (tests / helper clock).

    Returns:
        ``"12:34"``, or ``""`` when no usable start is known so callers can
        omit the label entirely.
    """
    if not since or int(since) <= 0:
        return ""
    moment = time.time() if now is None else float(now)
    return format_run_timer(int(max(moment - int(since), 0)))


def parse_activity_epoch(value: Any) -> int:
    """Return epoch seconds for a published ``last_activity_at`` value.

    Snapshot rows carry an ISO-8601 UTC string, while in-process callers may
    still hold a ``datetime`` or a raw epoch number.

    Parameters: value - ISO-8601 text, datetime, epoch number, or None.
    Returns: epoch seconds or zero for a missing or unparseable timestamp.
    """
    print(f"value={value}")
    if value is None or isinstance(value, bool):
        print(0)
        return 0
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        result = int(moment.astimezone(timezone.utc).timestamp())
        print(result)
        return result
    if isinstance(value, (int, float)):
        result = int(max(value, 0))
        print(result)
        return result
    text = str(value).strip()
    if not text:
        print(0)
        return 0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        print(0)
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    result = int(parsed.astimezone(timezone.utc).timestamp())
    print(result)
    return result


def task_estimate_label(row: Mapping) -> str:
    """Return only a numeric remaining forecast, omitting diagnostic display chatter.

    Parameters: row - published agent metadata containing an optional task estimate.
    Returns: a normalized minute/hour forecast, or empty text without a valid numeric estimate.
    """
    print(f"row={object.__repr__(row)}")
    estimate = row.get("task_time_estimate")
    result = ""
    if isinstance(estimate, Mapping) and estimate.get("status") in ("estimated", "overrun"):
        label = estimate.get("label")
        normalized = " ".join(label.split()) if isinstance(label, str) else ""
        match = re.fullmatch(r"(~(?:[0-9]+h(?: [0-9]+m)?|[0-9]+m) left)(?: · .*)?", normalized)
        result = match.group(1) if match else ""
    print(result)
    return result


def format_age_with_commit_counts(token: str, unpushed: int | None, behind: int | None) -> str:
    """Prefix a clock token with its positive commit counts in display order.

    Parameters: token - rendered clock; unpushed - local-only commits; behind - primary branch lag.
    Returns: the clock with optional up and down counters.
    """
    print(f"token={token}, unpushed={unpushed}, behind={behind}")
    badges = []
    if unpushed and unpushed > 0:
        badges.append(f"↑{unpushed}")
    if behind and behind > 0:
        badges.append(f"↓{behind}")
    result = f"{' '.join(badges)} · {token}" if badges and token else token
    print(result)
    return result


@dataclass(frozen=True)
class ActivityAgeBanner:
    """One metadata label pinned to a terminal's top-right corner.

    Attributes:
        since: The instant the label counts from, in epoch seconds — the run's
            start while ``running``, else the last file-change. The helper
            ticks the rendered text from it locally.
        rgb: Text color; grey metadata by default, RUNNING yellow for a live
            run, and the notes app's goal purple while that run pursues a
            ``/goal``.
        running: True renders the live ``12:34`` run timer instead of the
            ``5m ago`` age token.
        behind: Optional main checkout lag count, displayed left of the time.
        unpushed: Optional local-only commit count, displayed before the lag count.
        estimate_label: ACC local remaining-work forecast shown beside timed tasks.
        waiting_reset: True counts down to ``since`` with a leading minus sign.
        paused: True treats ``since`` as a fixed elapsed duration.
        antigravity_token: Exact launch to follow between status updates, if eligible.
        native_start: Unadjusted start of the published turn, in epoch seconds.
    """

    since: int
    rgb: tuple[int, int, int] = ACTIVITY_AGE_RGB
    running: bool = False
    waiting_reset: bool = False
    behind: int | None = None
    estimate_label: str = ""
    unpushed: int | None = None
    paused: bool = False
    antigravity_token: str = ""
    native_start: int = 0

    @classmethod
    def for_run(cls, since: int, *, goal: bool = False) -> "ActivityAgeBanner":
        """Return the ticking run-timer label for a live run start.

        Args:
            since: Run start in epoch seconds.
            goal: True when the run is pursuing an active ``/goal``, which
                paints the timer purple instead of yellow.

        Returns:
            A banner that renders ``12:34`` in the notes app's RUNNING yellow,
            or its goal purple for a goal-driven run.
        """
        return cls(
            since=since,
            rgb=GOAL_TIMER_RGB if goal else RUN_TIMER_RGB,
            running=True,
        )

    def text(self, now: float | None = None) -> str:
        """Render the activity clock and its Git badges.

        Parameters: self - activity banner; now - display time or the current clock when None.
        Returns: the clock token with optional commit badges or forecast.
        """
        print(f"self={self}, now={now}")
        if self.paused:
            token = format_run_timer(self.since)
        elif self.waiting_reset:
            moment = time.time() if now is None else float(now)
            token = f"-{format_run_timer(max(self.since - moment, 0))}"
        elif self.running:
            token = run_timer_text(self.since, now)
        else:
            token = activity_age_text(self.since, now)
        if token and self.estimate_label and (self.running or self.waiting_reset):
            token = f"{token} · {self.estimate_label}"
        result = format_age_with_commit_counts(token, self.unpushed, self.behind)
        print(result)
        return result

    def fingerprint(self) -> str:
        """Return the stable identity for skipping redundant writes.

        Parameters: self - activity banner.
        Returns: the clock, display mode, Git counts and forecast identity.
        """
        print(f"self={self}")
        r, g, b = self.rgb
        mode = "pause" if self.paused else "wait" if self.waiting_reset else "run" if self.running else "ago"
        result = (
            f"{int(self.since)}|{r:02x}{g:02x}{b:02x}|{mode}|"
            f"{self.behind or 0}|{self.estimate_label}|{self.unpushed or 0}"
            f"|{self.antigravity_token}|{self.native_start}"
        )
        print(result)
        return result


def activity_ages_for_entries(entries: Any) -> dict[str, ActivityAgeBanner]:
    """Pick the liveliest published row's clock and Git counts for each outline.

    A live run takes precedence over activity age. Otherwise use the checkout's
    file-change instant when available. Prefer a live tmux row over a registry
    bookmark with the same outline ID.

    Parameters: entries - published status rows with outline IDs, clock metadata and Git counts.
    Returns: a mapping of outline IDs to banners with usable clock instants.
    """
    print(f"entries={object.__repr__(entries)}")
    ages: dict[str, ActivityAgeBanner] = {}
    ranks: dict[str, tuple[int, int, float]] = {}
    for entry in entries or ():
        if not isinstance(entry, Mapping):
            continue
        outline_id = str(entry.get("note_id") or entry.get("tmux_name") or "").strip()
        if not outline_id:
            continue
        banner, since = _entry_banner(entry)
        if banner is None:
            continue
        rank = (
            1 if banner.running or banner.waiting_reset or banner.paused else 0,
            1 if str(entry.get("tmux_name") or "").strip() else 0,
            since,
        )
        if outline_id in ranks and ranks[outline_id] >= rank:
            continue
        counts = {
            field: value
            for field in ("behind", "unpushed")
            if type(value := entry.get(f"worktree_{field}")) is int and value > 0
        }
        if (entry.get("kind") == "antigravity" and entry.get("phase") in {"RUNNING", "DONE", "DRAFT"}
                and not (banner.paused or banner.waiting_reset)):
            banner = replace(banner, antigravity_token=str(entry.get("run_token") or ""),
                             native_start=parse_activity_epoch(entry.get("task_started_at")))
        banner = replace(banner, **counts)
        ages[outline_id] = banner
        ranks[outline_id] = rank
    print(ages)
    return ages


def _entry_banner(entry: Mapping) -> tuple[ActivityAgeBanner | None, float]:
    """Resolve a lifecycle timer or a category-colored idle age.

    Parameters: entry - published row with activity timestamps and elapsed time.
    Returns: frame banner and ranking instant, or None and zero when unknown.
    """
    print(f"entry={object.__repr__(entry)}")
    reset_at = parse_activity_epoch(entry.get("queued_reset_at"))
    if reset_at > time.time():
        result = (ActivityAgeBanner(
            since=reset_at, rgb=QUEUED_RESET_RGB, waiting_reset=True,
            estimate_label=task_estimate_label(entry)
        ), reset_at)
        print(result)
        return result
    paused = entry.get("paused_elapsed_seconds")
    if type(paused) is int and paused >= 0:
        color = GOAL_TIMER_RGB if entry.get("goal_active") else RUN_TIMER_RGB
        result = (ActivityAgeBanner(since=paused, rgb=color, paused=True),
                  parse_activity_epoch(entry.get("last_activity_at")))
        print(result)
        return result
    if entry.get("run_active"):
        run_since = parse_activity_epoch(entry.get("run_started_at"))
        if run_since > 0:
            banner = ActivityAgeBanner.for_run(
                run_since, goal=bool(entry.get("goal_active"))
            )
            result = (replace(banner, estimate_label=task_estimate_label(entry)), run_since)
            print(result)
            return result
    worked = parse_activity_epoch(entry.get("last_worked_at"))
    since = max(worked, parse_activity_epoch(entry.get("last_change_at")))
    if since <= 0:
        since = parse_activity_epoch(entry.get("last_activity_at"))
    if worked <= 0:
        # No work was ever seen on this terminal, so a stale checkout must not
        # age it past its own start. A restored window is usually idle, with no
        # run start to clamp against, so its tmux session's creation instant is
        # the floor that keeps a 3am checkout from aging a window opened four
        # minutes ago. Once the agent *has* worked, that instant is the answer
        # even when it predates this run: a session restored after a reboot
        # last worked two days ago, not when it was restored.
        since = max(
            since,
            parse_activity_epoch(entry.get("run_started_at")),
            parse_activity_epoch(entry.get("session_started_at")),
        )
    if since <= 0:
        print((None, 0.0))
        return None, 0.0
    color = TASK_COLORS.get(str(entry.get("category") or ""))
    rgb = tuple(bytes.fromhex(color)) if color else ACTIVITY_AGE_RGB
    result = (ActivityAgeBanner(since=since, rgb=rgb), since)
    print(result)
    return result
