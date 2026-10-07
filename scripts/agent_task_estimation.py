"""Learn active task time per structured-plan action in ACC's local state.

Only completed private workflows with trustworthy timing train the estimator.
SQLite owns calibration and live observations; notes documents are never opened.
Historical transcript scanning runs separately from the lifecycle publisher.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, quantiles
from typing import Any, Callable

from agent_workflow_status import WorkflowProgress, read_workflow_progress

HISTORY_FILENAME = 'task_time_history.sqlite3'
MIN_SAMPLES = 3
MAX_OBSERVATION_GAP = 30.0


def workflow_source(row: dict[str, Any]) -> Path | None:
    """Resolve only this registry session's private plan, or its legacy plan."""
    project = Path(str(row.get('project_path') or ''))
    if not project.is_absolute():
        return None
    env = row.get('launch_env') or {}
    candidate = Path(str(env.get('ACC_WORKFLOW_FILE') or '')) if isinstance(env, dict) else Path()
    session_id = str(row.get('id') or '')
    if (session_id and candidate.is_absolute()
            and candidate.parent == project / 'tmp' / 'workflow'
            and candidate.name == f'{session_id}.md'):
        return candidate
    return project / 'tmp' / 'workflow.md'


def _identity(progress: WorkflowProgress) -> str:
    """Fingerprint scope rather than progress, so edits invalidate old timing."""
    scope = (tuple(name for name, _ in progress.tasks),
             tuple((s.step, s.phase, s.action) for s in progress.microsteps))
    return hashlib.sha256(repr(scope).encode()).hexdigest()


def _finished(progress: WorkflowProgress) -> bool:
    """Require all enabled phase and action rows to be complete."""
    done, total = progress.counts
    return bool(total and done == total and progress.tasks
                and all(status in {'complete', 'skipped'} for _, status in progress.tasks))


def _seconds_label(seconds: float) -> str:
    """Round approximate durations up to minutes rather than false precision."""
    minutes = max(1, math.ceil(seconds / 60))
    hours, rest = divmod(minutes, 60)
    return f'{hours}h {rest}m' if hours and rest else f'{hours}h' if hours else f'{minutes}m'


class TaskTimeHistory:
    """Persist independent completed-task samples and live timing observations."""

    def __init__(self, state_dir: Path, *, timeout: float = 0.2):
        self.timeout = timeout
        self.path = Path(state_dir) / HISTORY_FILENAME

    def _connect(self) -> sqlite3.Connection:
        """Open a short transaction; concurrent backfill never owns poller state."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=self.timeout)
        # Calibration writes must commit while the poller reads its snapshot.
        # WAL lets readers and writers coexist without extending poller waits.
        connection.execute('PRAGMA journal_mode=WAL')
        connection.row_factory = sqlite3.Row
        connection.executescript('''
            CREATE TABLE IF NOT EXISTS samples (
                sample_key TEXT PRIMARY KEY, project TEXT, kind TEXT, model TEXT,
                seconds REAL, units INTEGER, recorded_at REAL, per_task INTEGER);
            CREATE TABLE IF NOT EXISTS observations (
                session TEXT PRIMARY KEY, scope TEXT, last_at REAL, working INTEGER,
                active REAL, step_active REAL, done INTEGER, covered INTEGER);
        ''')
        return connection

    def record_completed(self, key: str, *, seconds: float, units: int,
                         project: str = '', kind: str = '', model: str = '', per_task: bool = False) -> bool:
        """Add one unique measured sample; invalid measurements leave history intact."""
        if not key.strip() or not math.isfinite(seconds) or seconds <= 0 or units <= 0:
            raise ValueError('A sample needs an id, positive finite seconds and action count')
        with closing(self._connect()) as db, db:
            cursor = db.execute('INSERT OR IGNORE INTO samples VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                                (key, project, kind, model, seconds, units,
                                 datetime.now(timezone.utc).timestamp(), int(per_task)))
            # Keep a bounded recent calibration cohort, not an unbounded task archive.
            db.execute('DELETE FROM samples WHERE sample_key NOT IN '
                       '(SELECT sample_key FROM samples ORDER BY recorded_at DESC LIMIT 2000)')
            return bool(cursor.rowcount)

    def estimate(self, progress: WorkflowProgress, *, project: str = '', kind: str = '',
                 model: str = '', current_step_seconds: float = 0) -> dict[str, Any]:
        """Use median seconds/action from the narrowest sufficiently sized cohort."""
        done, total = progress.counts
        base = {'remaining_seconds': None, 'estimated_active_seconds': None,
                'lower_seconds': None, 'upper_seconds': None,
                'sample_count': 0, 'basis': '', 'history_kind': '', 'status': 'unavailable', 'label': ''}
        if not total or not progress.microsteps:
            return base
        if _finished(progress):
            return {**base, 'remaining_seconds': 0, 'status': 'complete', 'label': ''}
        with closing(self._connect()) as db:
            rows = list(db.execute('SELECT * FROM samples ORDER BY recorded_at DESC LIMIT 2000'))
        # Per-action rates and older whole-task totals are different units;
        # never mix their samples in one median. Prefer calibrated microsteps.
        cohort = []
        basis = ''
        per_task = False
        for per_task in (False, True):
            eligible = [r for r in rows if bool(r['per_task']) == per_task]
            groups = (
                ('project/model', [r for r in eligible if (r['project'], r['kind'], r['model']) == (project, kind, model)]),
                ('model', [r for r in eligible if (r['kind'], r['model']) == (kind, model)]),
                ('harness', [r for r in eligible if r['kind'] == kind]),
                ('all tasks', eligible),
            )
            for basis, cohort in groups:
                if len(cohort) >= MIN_SAMPLES:
                    break
            if len(cohort) >= MIN_SAMPLES:
                break
        if len(cohort) < MIN_SAMPLES:
            return {**base, 'status': 'learning', 'sample_count': len(rows),
                    'label': 'learning time estimates'}
        rates = [r['seconds'] if per_task else r['seconds'] / r['units'] for r in cohort]
        rate = median(rates)
        lower, _, upper = quantiles(rates, n=4, method='inclusive')
        remaining = max(total - done, 1)
        spent = max(current_step_seconds, 0)
        factor = remaining / total if per_task else remaining
        seconds = rate * factor - spent
        values = {**base, 'sample_count': len(cohort), 'basis': basis,
                  'history_kind': 'task totals' if per_task else 'microsteps',
                  'estimated_active_seconds': math.ceil(rate if per_task else rate * total)}
        if seconds <= 0:
            return {**values, 'status': 'overrun', 'label': 'past estimate'}
        return {**values, 'status': 'estimated', 'remaining_seconds': math.ceil(seconds),
                'lower_seconds': math.ceil(max(0, lower * factor - spent)),
                'upper_seconds': math.ceil(max(seconds, upper * factor - spent)),
                'label': f'~{_seconds_label(seconds)} left'}

    def observe(self, session: str, progress: WorkflowProgress, *, working: bool,
                now: datetime, project: str = '', kind: str = '', model: str = '', sample_id: str = '',
                run_started_at: datetime | None = None) -> dict[str, Any]:
        """Accumulate observed active time, excluding waits and unobserved long gaps."""
        done, total = progress.counts
        if not session or not total or not progress.microsteps:
            return self.estimate(progress, project=project, kind=kind, model=model)
        stamp = now.timestamp()
        scope = _identity(progress)
        with closing(self._connect()) as db, db:
            previous = db.execute('SELECT * FROM observations WHERE session=?', (session,)).fetchone()
            if previous is None or previous['scope'] != scope or done < previous['done']:
                # A first action may finish before the agent writes its initial plan.
                covered = working and (done == 0 or (done <= 1 and run_started_at is not None))
                active = max(0, stamp - run_started_at.timestamp()) if covered and run_started_at else 0.0
                step_active = 0.0
            else:
                gap = stamp - previous['last_at']
                covered = bool(previous['covered']) and 0 <= gap <= MAX_OBSERVATION_GAP
                active = previous['active']
                step_active = previous['step_active']
                if previous['working'] and 0 <= gap <= MAX_OBSERVATION_GAP:
                    active += gap
                    step_active += gap
                if done != previous['done']:
                    step_active = 0.0
                # Idle gaps are known idle, even when the monitor restarted.
                if not previous['working'] and gap >= 0:
                    covered = bool(previous['covered'])
            db.execute('INSERT OR REPLACE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (session, scope, stamp, int(working), active, step_active, done, int(covered)))
        if _finished(progress) and covered and active > 0:
            self.record_completed(f"history:{sample_id or session}:{scope}", seconds=active, units=total,
                                  project=project, kind=kind, model=model)
        return {**self.estimate(progress, project=project, kind=kind, model=model,
                                current_step_seconds=step_active),
                'observed_active_seconds': active}

    def active_seconds(self, session: str, progress: WorkflowProgress) -> float:
        """Read active time for the current scope without altering it."""
        with closing(self._connect()) as db:
            row = db.execute('SELECT active FROM observations WHERE session=? AND scope=?',
                             (session, _identity(progress))).fetchone()
        return row['active'] if row else 0.0

    def backfill(self, registry: list[dict[str, Any]], *,
                 interval_reader: Callable | None = None,
                 stop: Callable[[], bool] = lambda: False) -> int:
        """Import confirmed native work intervals for completed private plans once.

        Clamp intervals to the launch-to-final-plan window; resumed follow-up
        turns and idle time do not inflate the original task's sample. Legacy
        shared plan files cannot establish historical session ownership.
        """
        if interval_reader is None:
            from session_prompt_history import _codex_work_intervals
            interval_reader = _codex_work_intervals
        imported = 0
        for row in reversed(registry):
            if stop():
                break
            source = workflow_source(row)
            if source is None or source.name == 'workflow.md':
                continue
            progress = read_workflow_progress(source)
            if not _finished(progress):
                continue
            if row.get('kind') not in {'codex', 'qwen', 'openrouter', 'nvidia', 'api'}:
                continue
            key = f"history:{row.get('runtime_session_id') or row.get('id')}:{_identity(progress)}"
            with closing(self._connect()) as db:
                if db.execute('SELECT 1 FROM samples WHERE sample_key=?', (key,)).fetchone():
                    continue
            try:
                cutoff = datetime.fromtimestamp(source.stat().st_mtime, timezone.utc)
                started = datetime.fromisoformat(str(row.get('created_at') or '').replace('Z', '+00:00'))
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                intervals = interval_reader(row)
                # Merge overlapping evidence; restored transcripts can repeat turns.
                spans = sorted((max(a, started), min(b, cutoff)) for a, b in intervals
                               if min(b, cutoff) > max(a, started))
                merged: list[tuple[datetime, datetime]] = []
                for a, b in spans:
                    if merged and a <= merged[-1][1]:
                        merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
                    else:
                        merged.append((a, b))
                seconds = sum((b - a).total_seconds() for a, b in merged)
                if seconds <= 0:
                    continue
                env = row.get('launch_env') or {}
                imported += self.record_completed(key, seconds=seconds, units=progress.counts[1] if progress.microsteps else 1,
                           per_task=not bool(progress.microsteps),
                           project=str(row.get('project_path') or ''), kind=str(row.get('kind') or ''),
                           model=str(env.get('CODEX_AGENT_MODEL_NAME') or '') if isinstance(env, dict) else '')
            except (OSError, ValueError, TypeError):
                continue
        return imported


def read_plan_estimate(source: str | Path) -> dict[str, Any]:
    """Read the publisher's estimate for exactly this plan; never write from UI."""
    state = Path(os.environ.get('CODEX_AGENT_TRACKER_STATE_DIR',
                                Path.home() / '.local/state/codex-agent-tracker'))
    try:
        raw = json.loads((state / 'agent_status_snapshot.json').read_text(encoding='utf-8'))
        estimates = raw.get('workflow_estimates') if isinstance(raw, dict) else None
        path = Path(source)
        path = path if path.suffix == '.md' else path / 'tmp/workflow.md'
        result = estimates.get(str(path)) if isinstance(estimates, dict) else None
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


# One poller owns live observation writes; throttle them independently of 200ms
# lifecycle publication. Readers (Kitty and status-bar consumers) never train.
_ESTIMATE_TICKS: dict[Path, tuple[float, dict[str, Any]]] = {}


def attach_task_estimates(snapshot: dict[str, Any], registry: list[dict[str, Any]],
                         *, state_dir: Path, now: datetime) -> None:
    """Add local estimates to status rows and index captions by exact plan path."""
    previous_at, cached = _ESTIMATE_TICKS.get(state_dir, (float('-inf'), {}))
    refresh = now.timestamp() - previous_at >= 1 or now.timestamp() < previous_at
    rows_by_tmux = {str(row.get('tmux_name') or ''): row for row in registry}
    history = TaskTimeHistory(state_dir)
    estimates: dict[str, Any] = {}
    live_cache = {}
    for status in snapshot.get('entries') or []:
        name = str(status.get('tmux_name') or '')
        row = rows_by_tmux.get(name)
        source = workflow_source(row) if row else None
        if source is None:
            continue
        progress = read_workflow_progress(source)
        if not progress.tasks:
            continue
        scope = _identity(progress)
        identity = (scope, progress.counts, progress.stage, bool(status.get('run_active')))
        saved = cached.get(name)
        if not refresh and saved and saved[0] == identity:
            result = saved[1]
        else:
            env = row.get('launch_env') or {}
            fields = dict(project=str(row.get('project_path') or ''), kind=str(row.get('kind') or ''),
                          model=str(env.get('CODEX_AGENT_MODEL_NAME') or '') if isinstance(env, dict) else '')
            start = status.get('run_started_at')
            try:
                started = datetime.fromisoformat(start.replace('Z', '+00:00')) if start else None
            except (TypeError, ValueError, AttributeError):
                started = None
            if source.name == 'workflow.md':
                result = history.estimate(progress, **fields)
            else:
                result = history.observe(name, progress, working=bool(status.get('run_active')),
                                         now=now, run_started_at=started,
                                         sample_id=str(row.get('runtime_session_id') or row.get('id') or name), **fields)
        status['task_time_estimate'] = result
        estimates[str(source)] = result
        live_cache[name] = (identity, result)
    snapshot['workflow_estimates'] = estimates
    _ESTIMATE_TICKS[state_dir] = (now.timestamp() if refresh else previous_at, live_cache)
