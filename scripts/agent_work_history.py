"""Durable per-terminal work history for ACC agent sessions.

The tracker knows when an agent last worked only while that agent's process is
alive: ``active_started_at`` / ``active_completed_at`` live in the agent record
the turn-lifecycle hooks write, and that record dies with the process. So after
a reboot and a session restore, every terminal looks brand new — the grey age
label fell back to the restore instant and reported "7m ago" for terminals whose
agent had not worked for two days. This module keeps the one fact that has to
outlive the process:

  - ``last_worked_at`` — when this terminal's agent last finished (or was last
    seen) working. It is what the grey label means by "last activity".
  - ``working_since`` — the start of the run that is in flight right now, so the
    run timer can time *this run* instead of the agent process or the restore.

Both are keyed by the ACC tmux session name (``acc-<kind>-<registry id slug>``),
which :func:`tracker_sessions.build_tmux_session_name` derives from the registry
entry id: restoring a session reuses its registry row, so the key survives the
reboot that the tracker's own agent records do not.

Write cost is deliberately bounded — the monitor calls :meth:`WorkHistory.observe`
for every terminal on every tick, several times a minute:

  - a run *starting* or *ending* is authoritative and flushes immediately, so
    the fact worth surviving a crash is on disk as soon as it is known;
  - a run merely *continuing* only advances ``last_worked_at`` in memory and is
    flushed at most once per :data:`DEFAULT_FLUSH_INTERVAL_SECONDS`;
  - a tick that changes nothing writes nothing at all.

Components:
  - WorkRecord: one terminal's immutable ``working_since`` / ``last_worked_at``.
  - WorkHistory: the loaded store — ``observe`` per terminal, ``flush`` per tick.
  - load_work_history: cached loader so the monitor re-reads the file only when
    another process rewrote it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from acc_logging_utils import get_logger, log_call
from agent_phase_resolve import POSITIVE_RUN_EVIDENCE_REASONS

logger = get_logger(__name__)

WORK_HISTORY_FILENAME = "agent_work_history.json"

# Longest a continuing run may advance ``last_worked_at`` in memory before the
# store is rewritten. A run that ends normally flushes immediately; this bound
# only decides how much "was still working" a hard reboot may lose.
DEFAULT_FLUSH_INTERVAL_SECONDS = 60.0

# Terminals whose agent has not worked for this long are dropped on write, so
# the store tracks live terminals instead of growing with every session ever
# registered. The label has no use for an older instant anyway.
DEFAULT_RETENTION_SECONDS = 30.0 * 86400.0

# How long after a terminal's tmux session was created the *change-inferred*
# RUNNING signals stay untrusted as work.
#
# A restored session repaints its resumed transcript into a fresh pane over the
# first seconds of its life. That paint is a pane change like any other, so the
# publisher's change-inferred RUNNING reason fired for every restored Claude and
# Grok terminal right after a reboot and stamped ``last_worked_at`` = the restore
# instant. The durable history — the one fact that is supposed to outlive the
# process — then claimed a fleet of terminals had worked "8m ago" when they had
# not worked for hours, which is exactly the lie this module exists to prevent.
# (Codex terminals restore behind their prompt box and were never affected,
# which is why only those kept their true pre-reboot instants.)
#
# Positive evidence still counts from the first tick: an in-flight footer or a
# tracker-recorded turn means the agent really is working, so a session that
# resumes straight into a run is timed from that run's start. Only the weaker
# "the pane changed, so something must be running" inference waits out this
# window. 90s comfortably spans an observed replay (stamps landed 5-25s after
# session creation) while costing a genuinely-working restore nothing.
DEFAULT_STARTUP_SETTLE_SECONDS = 90.0


@dataclass(frozen=True)
class WorkRecord:
    """One terminal's work history.

    Attributes:
        working_since: Start of the run in flight, or None when idle.
        last_worked_at: When the agent last finished or was seen working, or
            None when this terminal has never been observed working.
    """

    working_since: datetime | None = None
    last_worked_at: datetime | None = None


EMPTY_RECORD = WorkRecord()


def _as_utc(value: Any) -> datetime | None:
    """Return a UTC datetime for an ISO instant, datetime, or None.

    Args:
        value: ISO-8601 text (optionally ``Z``-suffixed), a datetime, or
            anything unparsable.

    Returns:
        A timezone-aware UTC datetime, or None when absent or unparsable.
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
        logger.debug("unparsable work-history instant value=%r", text)
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _newest(*instants: datetime | None) -> datetime | None:
    """Return the newest of the given instants, or None when all are None."""
    known = [value for value in instants if value is not None]
    return max(known) if known else None


class WorkHistory:
    """Mutable work-history store for one state directory.

    The monitor loads it once, calls :meth:`observe` per terminal per tick, and
    calls :meth:`flush` at the end of the tick.
    """

    def __init__(
        self,
        records: Mapping[str, WorkRecord] | None = None,
        *,
        path: Path | None = None,
        flush_interval_seconds: float = DEFAULT_FLUSH_INTERVAL_SECONDS,
        retention_seconds: float = DEFAULT_RETENTION_SECONDS,
    ) -> None:
        """Initialize the store.

        Args:
            records: Loaded terminal key → record mapping.
            path: File the store persists to; None keeps it in memory (tests).
            flush_interval_seconds: Coalescing bound for non-authoritative
                updates (a run that is merely continuing).
            retention_seconds: Age past which idle terminals are dropped.
        """
        self._records: dict[str, WorkRecord] = dict(records or {})
        self._path = path
        self._flush_interval_seconds = max(float(flush_interval_seconds), 0.0)
        self._retention_seconds = max(float(retention_seconds), 0.0)
        self._dirty = False
        self._urgent = False
        self._last_flush_at: datetime | None = None
        self._mtime_ns: int | None = None

    @property
    def path(self) -> Path | None:
        """File this store persists to, or None for an in-memory store."""
        return self._path

    def get(self, key: str) -> WorkRecord:
        """Return the record for a terminal key, or the empty record.

        Args:
            key: ACC tmux session name.

        Returns:
            The stored record; :data:`EMPTY_RECORD` when the terminal is new.
        """
        return self._records.get(str(key or "").strip(), EMPTY_RECORD)

    @log_call(logger)
    def observe(
        self,
        key: str,
        *,
        working: bool,
        turn_started_at: datetime | None = None,
        turn_ended_at: datetime | None = None,
        correct_observed_start: bool = False,
        now: datetime | None = None,
    ) -> WorkRecord:
        """Fold one terminal's current work state into the store.

        Args:
            key: ACC tmux session name; blank keys are ignored.
            working: Whether the agent is working right now.
            turn_started_at: Tracker ``active_started_at`` for the in-flight
                turn, when the lifecycle hooks recorded one.
            turn_ended_at: Tracker ``active_completed_at`` — the instant the
                end-of-turn hook recorded. Always raises ``last_worked_at``.
            correct_observed_start: Replace a provisional monitor start with a
                run start calculated from a proven, advancing console counter.
            now: Reference clock; defaults to UTC now.

        Returns:
            The terminal's updated record (the empty record for a blank key).
        """
        name = str(key or "").strip()
        if not name:
            return EMPTY_RECORD
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        previous = self._records.get(name, EMPTY_RECORD)
        working_since = previous.working_since
        last_worked_at = previous.last_worked_at
        urgent = False

        ended_at = _as_utc(turn_ended_at)
        if ended_at is not None and (
            last_worked_at is None or ended_at > last_worked_at
        ):
            # The end-of-turn hook is the authoritative "the agent stopped
            # working here" instant; nothing observed may override it.
            last_worked_at = ended_at
            urgent = True

        started_at = _as_utc(turn_started_at)
        if working:
            if working_since is None:
                working_since = started_at or reference
                urgent = True
            elif started_at is not None and (
                started_at > working_since or correct_observed_start
            ) and started_at != working_since:
                # A fresh turn began without an idle tick, or a live console
                # counter corrected the provisional first observation.
                working_since = started_at
                urgent = True
            last_worked_at = _newest(last_worked_at, reference)
        elif working_since is not None:
            # The run ended: remember when, and stop timing it.
            last_worked_at = _newest(last_worked_at, ended_at or reference)
            working_since = None
            urgent = True

        record = WorkRecord(
            working_since=working_since, last_worked_at=last_worked_at
        )
        if record != previous:
            self._records[name] = record
            self._dirty = True
            self._urgent = self._urgent or urgent
        return record

    def forget(self, key: str) -> None:
        """Drop a terminal's record (its tmux session is gone for good).

        Args:
            key: ACC tmux session name.
        """
        name = str(key or "").strip()
        if name in self._records:
            del self._records[name]
            self._dirty = True
            self._urgent = True

    def as_document(self) -> dict[str, Any]:
        """Return the JSON document this store writes.

        Returns:
            ``{"sessions": {key: {"working_since": iso, "last_worked_at": iso}}}``
            with unknown instants rendered as empty strings.
        """
        sessions: dict[str, dict[str, str]] = {}
        for name, record in sorted(self._records.items()):
            sessions[name] = {
                "working_since": (
                    record.working_since.isoformat()
                    if record.working_since is not None
                    else ""
                ),
                "last_worked_at": (
                    record.last_worked_at.isoformat()
                    if record.last_worked_at is not None
                    else ""
                ),
            }
        return {"sessions": sessions}

    def _prune(self, now: datetime) -> None:
        """Drop idle terminals whose last work predates the retention window.

        Args:
            now: Reference clock.
        """
        if self._retention_seconds <= 0:
            return
        cutoff = now - timedelta(seconds=self._retention_seconds)
        stale = [
            name
            for name, record in self._records.items()
            if record.working_since is None
            and (record.last_worked_at is None or record.last_worked_at < cutoff)
        ]
        for name in stale:
            del self._records[name]
        if stale:
            logger.debug("pruned %d stale work-history entries", len(stale))

    @log_call(logger)
    def flush(self, *, now: datetime | None = None, force: bool = False) -> bool:
        """Persist the store when it changed and a write is due.

        A run that started or ended writes immediately; a run that is merely
        continuing waits out ``flush_interval_seconds`` so a busy fleet costs
        one small write a minute instead of one per monitor tick.

        Args:
            now: Reference clock; defaults to UTC now.
            force: Write whenever the store is dirty, ignoring the interval.

        Returns:
            True when a file was written, else False.
        """
        if not self._dirty or self._path is None:
            return False
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        if not (force or self._urgent or self._last_flush_at is None):
            elapsed = (reference - self._last_flush_at).total_seconds()
            if elapsed < self._flush_interval_seconds:
                return False
        self._prune(reference)
        payload = json.dumps(self.as_document(), indent=2, sort_keys=True) + "\n"
        temporary = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(payload, encoding="utf-8")
            temporary.replace(self._path)
        except OSError as error:
            # The label degrades to the old file-age fallback; never break the
            # monitor tick over a history write.
            logger.warning("work-history write failed path=%s: %s", self._path, error)
            return False
        self._dirty = False
        self._urgent = False
        self._last_flush_at = reference
        try:
            self._mtime_ns = self._path.stat().st_mtime_ns
        except OSError:
            self._mtime_ns = None
        return True

    def is_current(self) -> bool:
        """Return whether the file on disk still matches what this store wrote.

        Returns:
            True when no other process rewrote the file since the last read or
            write, so a cached instance may be reused without re-reading it.
        """
        if self._path is None:
            return True
        try:
            return self._path.stat().st_mtime_ns == self._mtime_ns
        except FileNotFoundError:
            return self._mtime_ns is None
        except OSError:
            return False

    @classmethod
    def load(
        cls,
        *,
        state_dir: Path | None = None,
        path: Path | None = None,
        flush_interval_seconds: float = DEFAULT_FLUSH_INTERVAL_SECONDS,
        retention_seconds: float = DEFAULT_RETENTION_SECONDS,
    ) -> "WorkHistory":
        """Read the store from disk.

        Args:
            state_dir: Tracker state directory owning the file.
            path: Explicit file path, overriding ``state_dir``.
            flush_interval_seconds: Coalescing bound for continuing runs.
            retention_seconds: Age past which idle terminals are dropped.

        Returns:
            The loaded store; an empty one when the file is missing or corrupt
            (a damaged history must never stop lifecycle publishing).
        """
        target = path or ((state_dir or Path(os.getcwd())) / WORK_HISTORY_FILENAME)
        records: dict[str, WorkRecord] = {}
        mtime_ns: int | None = None
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            mtime_ns = target.stat().st_mtime_ns
        except FileNotFoundError:
            raw = None
        except (OSError, ValueError) as error:
            logger.warning("unreadable work history path=%s: %s", target, error)
            raw = None
        sessions = raw.get("sessions") if isinstance(raw, dict) else None
        if isinstance(sessions, dict):
            for name, row in sessions.items():
                if not isinstance(row, Mapping):
                    continue
                key = str(name or "").strip()
                if not key:
                    continue
                records[key] = WorkRecord(
                    working_since=_as_utc(row.get("working_since")),
                    last_worked_at=_as_utc(row.get("last_worked_at")),
                )
        store = cls(
            records,
            path=target,
            flush_interval_seconds=flush_interval_seconds,
            retention_seconds=retention_seconds,
        )
        store._mtime_ns = mtime_ns
        return store


_CACHE: dict[Path, WorkHistory] = {}


@log_call(logger)
def load_work_history(
    *,
    state_dir: Path | None = None,
    path: Path | None = None,
) -> WorkHistory:
    """Return the work-history store for a state directory, cached per process.

    The monitor publishes several times a minute in one long-lived process, so
    the file is parsed once and then reused until another process rewrites it.

    Args:
        state_dir: Tracker state directory owning the file.
        path: Explicit file path, overriding ``state_dir``.

    Returns:
        The cached store, reloaded when the file changed underneath it.
    """
    target = path or ((state_dir or Path(os.getcwd())) / WORK_HISTORY_FILENAME)
    cached = _CACHE.get(target)
    if cached is not None and cached.is_current():
        return cached
    store = WorkHistory.load(path=target)
    _CACHE[target] = store
    return store


def resolve_last_worked_at(
    record: WorkRecord,
    *,
    turn_started_at: datetime | None = None,
    turn_ended_at: datetime | None = None,
) -> datetime | None:
    """Return the newest known "the agent worked here" instant for a terminal.

    Args:
        record: The terminal's stored record.
        turn_started_at: Live tracker ``active_started_at``, when known.
        turn_ended_at: Live tracker ``active_completed_at``, when known.

    Returns:
        The newest of the stored and live instants, or None when this terminal
        has never been seen working.
    """
    return _newest(
        record.last_worked_at,
        record.working_since,
        _as_utc(turn_started_at),
        _as_utc(turn_ended_at),
    )


@log_call(logger)
def run_evidence_survives_startup(
    phase_reason: str | None,
    *,
    active_turn: bool = False,
    session_started_at: datetime | None = None,
    now: datetime | None = None,
    settle_seconds: float = DEFAULT_STARTUP_SETTLE_SECONDS,
) -> bool:
    """Return whether a RUNNING phase may be recorded as work right now.

    A session restore repaints its resumed transcript into a brand-new pane, so
    for the first seconds of a terminal's life "the pane changed" is not
    evidence that the agent is working (see
    :data:`DEFAULT_STARTUP_SETTLE_SECONDS`). Positive evidence — the CLI's
    in-flight footer, or a turn the tracker's lifecycle hooks recorded — is
    trusted from the first tick.

    Args:
        phase_reason: The winning :class:`~agent_phase_resolve.LifecycleDecision`
            reason for this tick.
        active_turn: Whether the tracker has a turn in flight for this terminal.
        session_started_at: When this terminal's tmux session was created; None
            (unknown age) is treated as settled, keeping pre-existing terminals
            unaffected.
        now: Reference clock; defaults to UTC now.
        settle_seconds: Length of the startup window.

    Returns:
        ``True`` when this tick's evidence may advance the durable history.
    """
    if active_turn or str(phase_reason or "") in POSITIVE_RUN_EVIDENCE_REASONS:
        return True
    started = _as_utc(session_started_at)
    if started is None:
        return True
    reference = _as_utc(now) or datetime.now(timezone.utc)
    age_seconds = (reference - started).total_seconds()
    if age_seconds >= max(float(settle_seconds), 0.0):
        return True
    logger.debug(
        "startup settle: ignoring %s as work (session %.1fs old)",
        phase_reason,
        age_seconds,
    )
    return False


__all__ = [
    "DEFAULT_FLUSH_INTERVAL_SECONDS",
    "DEFAULT_RETENTION_SECONDS",
    "DEFAULT_STARTUP_SETTLE_SECONDS",
    "EMPTY_RECORD",
    "WORK_HISTORY_FILENAME",
    "WorkHistory",
    "WorkRecord",
    "load_work_history",
    "resolve_last_worked_at",
    "run_evidence_survives_startup",
]
