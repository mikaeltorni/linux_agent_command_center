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

The native outline library owns clock rendering and row selection. Python
normalizes datetime inputs and restores the public banner records.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

try:
    from acc_native import call
except ModuleNotFoundError:
    from scripts.acc_native import call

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
    Parameters: seconds - elapsed seconds.
    Returns: formatted time text.
    """
    print(f"seconds={seconds}", file=sys.stderr)
    result = call(None, "activity_age", action="compact", seconds=int(seconds))
    print(result, file=sys.stderr)
    return result


def format_activity_ago(seconds: int) -> str:
    """Return the ``5m ago`` token for an elapsed duration.
    Parameters: seconds - elapsed seconds.
    Returns: formatted time text.
    """
    print(f"seconds={seconds}", file=sys.stderr)
    result = f"{format_duration_compact(seconds)} ago"
    print(result, file=sys.stderr)
    return result


def _time_token(mode: str, since: int, now: float | None) -> str:
    """Render a terminal time token with the native display clock.
    Parameters: mode - display mode; since - instant or paused duration; now - optional epoch.
    Returns: undecorated time text.
    """
    print(f"mode={mode} since={since} now={now}", file=sys.stderr)
    result = call(None, "activity_age", action="time", mode=mode, since=int(since or 0),
                  now=time.time() if now is None else float(now))
    print(result, file=sys.stderr)
    return result


def activity_age_text(since: int, now: float | None = None) -> str:
    """Render the grey age token for an absolute activity instant.
    Parameters: since - start epoch; now - optional current epoch.
    Returns: formatted time text.
    """
    print(f"since={since} now={now}", file=sys.stderr)
    result = _time_token("ago", since, now)
    print(result, file=sys.stderr)
    return result


def format_run_timer(seconds: int) -> str:
    """Return a clock-style run timer such as ``0:07``, ``12:34``, or ``2:05:09``.
    Parameters: seconds - elapsed seconds.
    Returns: formatted time text.
    """
    print(f"seconds={seconds}", file=sys.stderr)
    result = call(None, "activity_age", action="clock", seconds=int(seconds))
    print(result, file=sys.stderr)
    return result


def run_timer_text(since: int, now: float | None = None) -> str:
    """Render the ticking run timer for an absolute run-start instant.
    Parameters: since - start epoch; now - optional current epoch.
    Returns: formatted time text.
    """
    print(f"since={since} now={now}", file=sys.stderr)
    result = _time_token("run", since, now)
    print(result, file=sys.stderr)
    return result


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


def _forecast(row: Mapping) -> dict:
    """Forward only forecast fields used by the display.
    Parameters: row - published agent status.
    Returns: text fields from the optional forecast.
    """
    print("row=<status>", file=sys.stderr)
    estimate = row.get("task_time_estimate")
    result = {key: estimate[key] for key in ("status", "label")
              if isinstance(estimate, Mapping) and isinstance(estimate.get(key), str)}
    print("result=<forecast>", file=sys.stderr)
    return result


def task_estimate_label(row: Mapping) -> str:
    """Return only a numeric remaining forecast, omitting diagnostic display chatter.

    Parameters: row - published agent metadata containing an optional task estimate.
    Returns: a normalized minute/hour forecast, or empty text without a valid numeric estimate.
    """
    print(f"row={object.__repr__(row)}")
    result = call(None, "activity_age", action="forecast", estimate=_forecast(row))
    print(result, file=sys.stderr)
    return result


def format_age_with_commit_counts(token: str, unpushed: int | None, behind: int | None) -> str:
    """Prefix a clock token with its positive commit counts in display order.

    Parameters: token - rendered clock; unpushed - local-only commits; behind - primary branch lag.
    Returns: the clock with optional up and down counters.
    """
    print(f"token={token}, unpushed={unpushed}, behind={behind}")
    result = call(None, "activity_age", action="counts", token=token,
                  unpushed=unpushed or 0, behind=behind or 0)
    print(result, file=sys.stderr)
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
        Parameters: cls - banner type; since - start epoch; goal - whether a goal is active.
        Returns: a live timer banner.
        """
        print(f"cls={cls} since={since} goal={goal}", file=sys.stderr)
        result = cls(
            since=since,
            rgb=GOAL_TIMER_RGB if goal else RUN_TIMER_RGB,
            running=True,
        )
        print(result, file=sys.stderr)
        return result

    @property
    def mode(self) -> str:
        """Choose the time mode shared by the rendered text and cache identity.
        Parameters: self - terminal banner.
        Returns: the selected native display mode.
        """
        print("self=<banner>", file=sys.stderr)
        result = "pause" if self.paused else "wait" if self.waiting_reset else "run" if self.running else "ago"
        print(result, file=sys.stderr)
        return result

    def text(self, now: float | None = None) -> str:
        """Render the activity clock and its Git badges.

        Parameters: self - activity banner; now - display time or the current clock when None.
        Returns: the clock token with optional commit badges or forecast.
        """
        print(f"self=<banner> now={now}", file=sys.stderr)
        mode = self.mode
        token = _time_token(mode, self.since, now)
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
        print("self=<banner>", file=sys.stderr)
        r, g, b = self.rgb
        mode = self.mode
        result = (
            f"{int(self.since)}|{r:02x}{g:02x}{b:02x}|{mode}|"
            f"{self.behind or 0}|{self.estimate_label}|{self.unpushed or 0}"
            f"|{self.antigravity_token}|{self.native_start}"
        )
        print("result=<fingerprint>", file=sys.stderr)
        return result


def _clock_row(row: Mapping) -> dict:
    """Normalize native timestamps and limit data to clock fields.
    Parameters: row - published agent status.
    Returns: one JSON-compatible clock input.
    """
    print("row=<status>", file=sys.stderr)
    result = {key: str(row.get(key) or "") for key in
              ("tmux_name", "note_id", "category", "kind", "phase", "run_token")}
    result.update({key: parse_activity_epoch(row[key]) for key in (
        "queued_reset_at", "last_activity_at", "run_started_at", "last_worked_at",
        "last_change_at", "session_started_at", "task_started_at"
    ) if key in row})
    result.setdefault("task_started_at", 0)
    result.update({key: row[key] for key in ("paused_elapsed_seconds", "worktree_behind", "worktree_unpushed")
                   if type(row.get(key)) is int})
    result.update(run_active=bool(row.get("run_active")), goal_active=bool(row.get("goal_active")),
                  task_time_estimate=_forecast(row))
    print("result=<clock>", file=sys.stderr)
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
    rows = [_clock_row(row) for row in entries or () if isinstance(row, Mapping)]
    colors = dict(idle=ACTIVITY_AGE_RGB, goal=GOAL_TIMER_RGB, run=RUN_TIMER_RGB, reset=QUEUED_RESET_RGB,
                  categories={name: tuple(bytes.fromhex(code)) for name, code in TASK_COLORS.items()})
    selected = call(None, "activity_age", action="banners", rows=rows, now=time.time(), colors=colors)
    result = {}
    for key, fields in selected.items():
        fields["rgb"] = tuple(fields["rgb"])
        result[key] = ActivityAgeBanner(**fields)
    print(f"banners={len(result)}", file=sys.stderr)
    return result
