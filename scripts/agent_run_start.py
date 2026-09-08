"""Live-run start instants for ACC agent terminals.

phrase_automation already renders a ticking run timer beside every in-progress
note, but it has to resolve that run's start itself: its
``merge_published_statuses`` notes that "the run timer's start instant is
resolved locally … and ACC does not publish one". This module closes that gap on
the ACC side so the terminal frame, the published snapshot, and the notes row
all time the same run from the same instant.

The start is resolved from **harness-neutral** sources only, newest-first, so
claude, codex, grok, … all time identically:

  1. the tracker agent record's ``started_at`` (the agent process start the
     tracker writes for every kind);
  2. the ACC session registry row's ``last_opened_at`` (covers registry-only
     rows the tracker never recorded an agent for). The row's ``created_at`` is
     deliberately *not* used: it dates the record, so a resumed session timed
     from it reports the age of its first launch — the stale "2 days ago" timer
     this module exists to fix;
  3. the linked tmux session's ``#{session_created}``, written by tmux itself,
     which survives a tracker or monitor restart.

Only *live* runs get a start: a dead session must show no timer rather than a
frozen one, which mirrors phrase_automation's ``resolve_run_started_at``.

Components:
  - RUN_ACTIVE_PHASES: phases whose run time is still accruing.
  - run_phase_is_active: phase-name predicate for those phases.
  - parse_tmux_session_starts: pure parser for the tmux probe output.
  - list_acc_tmux_session_starts: one cached-free ``tmux list-sessions`` probe.
  - resolve_run_started_at: the newest-first resolution described above.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from acc_logging_utils import get_logger

logger = get_logger(__name__)

# Phases whose run is still in flight, and so still worth timing. Every other
# phase (DONE, DRAFT, STOPPED, INTERRUPTED) is idle or finished: its run time
# stopped accruing. Mirrors phrase_automation's ``_TIMED_PHASES`` so a terminal
# and its note never disagree about whether a run is still active.
RUN_ACTIVE_PHASES = frozenset({"RUNNING", "ATTN"})

# Hard limit for the tmux probe so a wedged server can never stall the monitor
# loop that owns outlines, snapshots, and lifecycle publishing.
TMUX_TIMEOUT_SECONDS = 5.0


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


def parse_tmux_session_starts(output: str) -> dict[str, datetime]:
    """Parse ``session_name<TAB>session_created`` lines into UTC instants.

    Args:
        output: Raw ``tmux list-sessions`` output in the tab-separated
            ``#{session_name}`` / ``#{session_created}`` format.

    Returns:
        ACC session name → creation instant. Rows that are not ``acc-*`` or
        whose epoch field is missing/unparsable are skipped rather than failing
        the whole probe.
    """
    starts: dict[str, datetime] = {}
    for line in (output or "").splitlines():
        session_name, separator, raw_epoch = line.partition("\t")
        session_name = session_name.strip()
        if not separator or not session_name.startswith("acc-"):
            continue
        try:
            epoch = int(float(raw_epoch.strip()))
        except ValueError:
            continue
        if epoch <= 0:
            continue
        starts[session_name] = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return starts


def list_acc_tmux_session_starts(
    run: Callable[..., Any] | None = None,
) -> dict[str, datetime]:
    """Return live ACC tmux session creation instants keyed by session name.

    One ``tmux list-sessions`` call per monitor tick covers every terminal, so
    this never scales with the number of live agents.

    Args:
        run: Injectable ``subprocess.run`` replacement for tests.

    Returns:
        Session name → UTC start instant; empty when tmux is missing or the
        command fails (a probe failure must never raise into the poll loop).
    """
    runner = run or subprocess.run
    if run is None and not shutil.which("tmux"):
        return {}
    try:
        result = runner(
            ["tmux", "list-sessions", "-F", "#{session_name}\t#{session_created}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=TMUX_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("tmux session-start probe failed error=%s", error)
        return {}
    if getattr(result, "returncode", 1) != 0:
        return {}
    return parse_tmux_session_starts(getattr(result, "stdout", "") or "")


def resolve_run_started_at(
    agent: Mapping[str, Any] | None,
    registry_row: Mapping[str, Any] | None,
    *,
    tmux_name: str = "",
    tmux_starts: (
        Mapping[str, datetime] | Callable[[], Mapping[str, datetime]] | None
    ) = None,
) -> datetime | None:
    """Return when a live run started, or None when no start is known.

    Args:
        agent: Tracker agent record for the session, or None.
        registry_row: ACC session registry row for the session, or None. Only
            ``last_opened_at`` is read: ``created_at`` dates the record, not
            this run, so a resumed session would time from its first launch
            (the "2 days ago" timer this resolver replaces).
        tmux_name: Linked ``acc-*`` tmux session name ("" when none).
        tmux_starts: Session name → creation instant, or a callable returning
            that mapping. A callable is invoked only when the tracker and
            registry could not answer, so the monitor forks ``tmux`` solely for
            sessions that actually need the fallback clock.

    Returns:
        The run's UTC start instant from the first source that knows one, else
        None so callers omit the timer entirely.
    """
    started = parse_iso_instant((agent or {}).get("started_at"))
    if started is not None:
        return started
    opened = parse_iso_instant((registry_row or {}).get("last_opened_at"))
    if opened is not None:
        return opened
    session = str(tmux_name or "").strip()
    if not session or tmux_starts is None:
        return None
    starts = tmux_starts() if callable(tmux_starts) else tmux_starts
    session_start = (starts or {}).get(session)
    if session_start is None:
        return None
    return session_start.astimezone(timezone.utc)
