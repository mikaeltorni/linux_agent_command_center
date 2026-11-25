"""Live-run start instants for ACC agent terminals.

phrase_automation already renders a ticking run timer beside every in-progress
note, but it has to resolve that run's start itself: its
``merge_published_statuses`` notes that "the run timer's start instant is
resolved locally … and ACC does not publish one". This module closes that gap on
the ACC side so the terminal frame, the published snapshot, and the notes row
all time the same run from the same instant.

The timer answers one question — *how long has the agent been working on this
turn* — so only evidence about the **run** may start it:

  1. the tracker agent record's ``active_started_at`` while ``active_turn`` is
     set, which the turn-start hook writes for every harness;
  2. the monitor's own ``working_since`` from the durable work history, for the
     terminals whose turns the tracker never recorded. Codex uses this fallback
     only after its live footer counter advances across two monitor samples.

Nothing else qualifies. Earlier versions fell back to the agent *process*
start, the registry row's ``last_opened_at``, and the tmux session's creation
instant, none of which time a run: after a reboot and a session restore every
terminal carried a fresh one of those, so any momentary RUNNING flash started a
timer nobody had asked for — hours old on a terminal that had done nothing.
When those precise sources are missing, resolve_display_run_started_at keeps
a provisional clock from the first active display observation. That clock is
not work or readiness evidence. It survives redraws and monitor restarts, is
replaced by precise evidence when available, and clears when the task is idle.
Dead sessions never accrue a clock.

Components:
  - RUN_ACTIVE_PHASES: phases whose run time is still accruing.
  - run_phase_is_active: phase-name predicate for those phases.
  - parse_iso_instant: shared tracker/registry timestamp parser.
  - resolve_run_started_at: the precise run-only resolution described above.
  - resolve_display_run_started_at: stable provisional presentation clocks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from acc_logging_utils import get_logger

logger = get_logger(__name__)

# Phases whose run is still in flight, and so still worth timing. Every other
# phase is idle or finished: its run time stopped accruing.
#
# ATTN is deliberately *not* here, unlike phrase_automation's ``_TIMED_PHASES``.
# An attention pulse means the agent stopped to ask the human something, so the
# agent is not working — the terminal wearing a ticking clock while it waits for
# a keystroke is the "timer running for no reason" this set excludes. The idle
# terminal shows its grey "last worked" age instead, and the ATTN color still
# marks it as needing attention.
RUN_ACTIVE_PHASES = frozenset({"RUNNING"})


def resolve_display_run_started_at(
    phase: str,
    started_at: datetime | None,
    activity: dict[str, Any],
    now: datetime,
) -> datetime | None:
    """Keep a stable presentation clock while a task is displayed as active.

    Parameters: phase - resolved lifecycle phase; started_at - precise hook or
        proven footer start, if known; activity - this pane's mutable display
        metadata; now - current UTC observation time.
    Returns: Precise or first-observed task start while active, else None.

    This fallback does not mark work history or readiness as proven. It times
    the active display from its first observation, never process/file age.
    """
    print(f"phase={phase} started_at={started_at} activity={object.__repr__(activity)} now={now}")
    if not run_phase_is_active(phase):
        activity.pop("display_run_started_at", None)
        print(started_at)
        return started_at
    result = started_at or parse_iso_instant(activity.get("display_run_started_at")) or now
    activity["display_run_started_at"] = result.isoformat()
    print(result)
    return result


def run_phase_is_active(phase: Any) -> bool:
    """Return whether a published phase name still accrues run time.

    Args:
        phase: Published phase string (``"RUNNING"``, ``"DONE"``, …) or None.

    Returns:
        True for an in-flight phase, else False.
    """
    return str(phase or "").strip().upper() in RUN_ACTIVE_PHASES


def parse_iso_instant(value: Any) -> datetime | None:
    """Return a UTC datetime for a tracker/registry ISO timestamp.

    Args:
        value: ISO-8601 text (optionally ``Z``-suffixed), a ``datetime``, or
            anything unparsable.

    Returns:
        A timezone-aware UTC datetime, or None when the value is missing or
        cannot be parsed.
    """
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        logger.debug("unparsable run-start timestamp value=%r", text)
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_run_started_at(
    agent: Mapping[str, Any] | None,
    *,
    active_turn: bool | None = None,
    working_since: datetime | None = None,
    allow_observed_codex: bool = False,
) -> datetime | None:
    """Return when the run in flight started, or None when nothing is running.

    Args:
        agent: Tracker agent record for the session, or None.
        active_turn: Whether a turn is in flight; read from ``agent`` when None.
        working_since: The monitor's own observed start for this terminal's
            current working streak (the work history's ``working_since``), used
            when the tracker recorded no turn.
        allow_observed_codex: True only after successive live Codex footer
            counters prove a run is advancing despite a missing start hook.

    Returns:
        The run's UTC start instant, or None so callers omit the timer. A
        terminal with no evidence of a run in flight always returns None: a
        process, registry, or tmux start would time something else entirely.
    """
    record = agent or {}
    turn_active = (
        bool(record.get("active_turn")) if active_turn is None else bool(active_turn)
    )
    if turn_active:
        started = parse_iso_instant(record.get("active_started_at"))
        if started is not None:
            return started
    if str(record.get("kind") or "").strip().lower() == "codex" and not allow_observed_codex:
        return None
    if working_since is not None:
        # Read through the shared parser so a naive instant means UTC, exactly
        # as it does for recorded timestamps, instead of the local zone.
        return parse_iso_instant(working_since)
    logger.debug(
        "no run start for token=%r; publishing no timer",
        record.get("token"),
    )
    return None


def resolve_paused_run_clock(
    started_at: datetime | None, *, now: datetime, running: bool, waiting: bool,
    native_started_at: datetime | None, previous: dict[str, Any] | None,
) -> tuple[datetime | None, int | None, dict[str, Any]]:
    """Preserve active elapsed time while the agent waits for input.

    Parameters: started_at - current display clock source; now - tracker sample;
        running - whether work is active; waiting - whether the agent is blocked;
        native_started_at - turn identity if known; previous - prior clock state.
    Returns: adjusted start, fixed elapsed seconds while waiting, and saved clock state.
    """
    print(f"started_at={started_at} now={now} running={running} waiting={waiting} native_started_at={native_started_at} previous={previous}")
    memo = previous if isinstance(previous, dict) else {}
    old_turn = parse_iso_instant(memo.get("native_started_at"))
    same_turn = old_turn is None or native_started_at is None or old_turn == native_started_at
    old_start = parse_iso_instant(memo.get("display_start")) if same_turn else None
    wait_start = parse_iso_instant(memo.get("wait_start")) if same_turn else None
    offset = memo.get("offset", 0) if same_turn else 0
    if type(offset) not in (int, float) or not -32_503_680_000 < offset < 32_503_680_000:
        offset = 0
    state: dict[str, Any] = {}
    paused_elapsed = None
    adjusted = started_at
    if waiting:
        wait_start = wait_start or now
        base = old_start or started_at or native_started_at or wait_start
        paused_elapsed = max(0, int((wait_start - base).total_seconds()))
        adjusted = None
        state = {"display_start": base.isoformat(), "wait_start": wait_start.isoformat(), "offset": offset}
    elif running and started_at is not None:
        if old_start is not None and wait_start is not None:
            elapsed = max(0, (wait_start - old_start).total_seconds())
            offset = (now - timedelta(seconds=elapsed) - started_at).total_seconds()
        adjusted = started_at + timedelta(seconds=offset)
        state = {"display_start": adjusted.isoformat(), "offset": offset}
    turn = native_started_at or old_turn
    if state and turn is not None:
        state["native_started_at"] = turn.isoformat()
    result = (adjusted, paused_elapsed, state)
    print(result)
    return result
