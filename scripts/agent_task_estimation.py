"""Learn active task time per structured-plan action in ACC's local state.

Only completed private workflows with trustworthy timing train the estimator.
SQLite owns calibration and live observations; notes documents are never opened.
Historical transcript scanning runs separately from the lifecycle publisher.
"""

from __future__ import annotations
import sys

import hashlib
import json
import math
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, quantiles
from typing import Any, Callable, Iterator

from agent_workflow_status import (WorkflowProgress, assigned_workflow_path, read_workflow_progress, read_workflow_request,
                                   workflow_current_code_step, workflow_code_roles, is_code_stage)
from agent_model_catalog import split_model_effort, vibe_model_preset
from agent_workflow_status_timing import (
    MIN_SAMPLES, _matching_cohort, live_rate, measured_seconds, stage_profiles, task_rates,
)

# Saved samples used these IDs before the cycle gained testing and debugging.
HISTORY_STAGES = {'tests': '3.1', 'code': '3.2', 'commit': '3.3'}
HISTORY_FILENAME = 'task_time_history.sqlite3'
# Loaded monitors were measured publishing up to 56 seconds apart.
MAX_OBSERVATION_GAP = 90.0


def workflow_source(row: dict[str, Any]) -> Path | None:
    """Resolve the registered session's plan or its legacy project fallback.

    Parameters: row - registry session metadata.
    Returns: plan path, or None without an absolute project directory.
    """
    print(f'row={object.__repr__(row)}')
    project = Path(str(row.get('project_path') or ''))
    result = None
    if project.is_absolute():
        result = assigned_workflow_path(row) or project / 'tmp' / 'workflow.md'
    print(result)
    return result


def _identity(progress: WorkflowProgress) -> str:
    """Fingerprint scope rather than progress, so edits invalidate old timing.

    Parameters: progress - parsed plan containing private action text.
    Returns: the scope fingerprint.
    """
    print("progress=<private workflow>")
    scope = (tuple(name for name, _ in progress.tasks),
             tuple((s.step, s.phase, s.action) for s in progress.microsteps))
    result = hashlib.sha256(repr(scope).encode()).hexdigest()
    print(result)
    return result


def _finished(progress: WorkflowProgress) -> bool:
    """Require all enabled phase and action rows to be complete.

    Parameters: progress - parsed plan with phase and action states.
    Returns: whether all required work is complete.
    """
    print("progress=<private workflow>")
    done, total = progress.counts
    result = bool(total and done == total and progress.tasks
                  and all(status in {'complete', 'skipped'} for _, status in progress.tasks))
    print(result)
    return result


def _seconds_label(seconds: float) -> str:
    """Round approximate durations up to minutes rather than false precision."""
    minutes = max(1, math.ceil(seconds / 60))
    hours, rest = divmod(minutes, 60)
    return f'{hours}h {rest}m' if hours and rest else f'{hours}h' if hours else f'{minutes}m'


def task_time_dimensions(row: dict[str, Any]) -> tuple[str, str]:
    """Read explicit raw launch selectors; never infer them from prompt text.

    Antigravity folds the effort tier into the ``--model`` slug itself
    (``gemini-4-neon-high``), so an explicit effort flag is absent; the tier is
    split back out of the model value so every harness reports it the same way.

    Parameters: row - registry metadata including optional launch selectors.
    Returns: the raw model and normalized reasoning effort, empty when unknown.
    """
    print("row=<private session>", file=sys.stderr)
    kind = str(row.get('kind') or '')
    env = row.get('launch_env')
    env = env if isinstance(env, dict) else {}
    model = str(row.get('observed_model') or env.get('ACC_MODEL_NAME') or '').strip()
    effort = str(row.get('reasoning_effort') or env.get('ACC_REASONING_EFFORT') or '').strip().lower()
    command = row.get('launch_command')
    command_effort = ''
    if not isinstance(command, list):
        if not effort and model:
            _, effort = split_model_effort(kind, model)
        print(f"model={model} effort={effort}")
        return model, effort
    values = {'-m', '--model', '-c', '--config', '--effort', '--thinking', '--reasoning-effort', '--variant',
              '--id', '--session-id', '--session', '--permission-mode'}
    index = 1
    while index < len(command):
        token = command[index]
        if not isinstance(token, str) or token == '--' or token == '--prompt':
            break
        flag, separator, value = token.partition('=')
        if flag in values:
            if not separator:
                index += 1
                if index >= len(command) or not isinstance(command[index], str) or command[index].startswith('-'):
                    break
                value = command[index]
            if flag in {'-m', '--model'}:
                if not row.get('observed_model'):
                    model = value.strip()
                _, command_effort = split_model_effort(kind, value)
            elif flag in {'--effort', '--thinking', '--reasoning-effort', '--variant'}:
                effort = value.strip().lower()
            elif flag in {'-c', '--config'}:
                key, equals, setting = value.partition('=')
                if key.strip() == 'model_reasoning_effort' and equals:
                    effort = setting.strip().strip('"\'').lower()
        elif not token.startswith('-'):
            break
        index += 1
    if not effort:
        effort = command_effort or split_model_effort(kind, model)[1]
    print(f"model={model} effort={effort}")
    return model, effort


def _historical_dimensions(row: dict[str, Any], started: datetime,
                           cutoff: datetime) -> tuple[str, str] | None:
    """Use exact transcript turn contexts; exclude mixed-model/effort tasks."""
    from session_prompt_history import _records, _transcript_files
    recorded = set()
    for record in _records(_transcript_files(row)):
        if record.get('type') != 'turn_context' or not isinstance(record.get('payload'), dict):
            continue
        try:
            at = datetime.fromisoformat(str(record.get('timestamp') or '').replace('Z', '+00:00'))
            at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if not started <= at <= cutoff:
            continue
        payload = record['payload']
        if isinstance(payload.get('model'), str) and isinstance(payload.get('effort'), str):
            recorded.add((payload['model'].strip(), payload['effort'].strip().lower()))
    if len(recorded) > 1:
        return None
    return next(iter(recorded)) if recorded else task_time_dimensions(row)


def _task_measurement(row: dict[str, Any], turn_id: str, started: datetime, cutoff: datetime,
                      interval_reader: Callable | None,
                      state_dir: Path | None = None) -> tuple | None:
    """Read one finished task's selectors and active intervals from its native harness.

    Parameters: row - registry metadata; turn_id - submitted turn identity, or empty;
        started - task boundary; cutoff - last plan edit;
        interval_reader - Codex-family reader, or None when only selectors are needed;
        state_dir - ACC state directory for Antigravity status journals, or None.
    Returns: (model, effort) and active intervals, or None without confirmed evidence.
    """
    print(f"row=<private session> turn_id={turn_id} started={started} cutoff={cutoff} "
          f"interval_reader={interval_reader} state_dir={state_dir}", file=sys.stderr)
    if row.get('kind') == 'vibe':
        from session_prompt_history_vibe_timing import vibe_task_timing
        result = vibe_task_timing(row, turn_id)
    elif row.get('kind') == 'claude':
        from session_prompt_history_claude_timing import claude_task_timing
        result = claude_task_timing(row, started, cutoff)
    elif row.get('kind') == 'antigravity':
        from session_prompt_history_antigravity_timing import antigravity_task_timing
        result = antigravity_task_timing(row, started, cutoff, state_dir) if state_dir is not None else None
    else:
        dimensions = _historical_dimensions(row, started, cutoff)
        result = None if dimensions is None else (dimensions, interval_reader(row) if interval_reader else [])
    print(result, file=sys.stderr)
    return result


def _adaptive_remaining(rates: list[float], remaining: int, done: int,
                        spent: float, active: float | None) -> dict[str, Any]:
    """Combine measured pace with the residual time of a surviving action.

    Parameters: rates - historical or live seconds per action; remaining - unfinished actions;
        done - finished actions; spent - active time in the current action;
        active - trustworthy cumulative active time, or None.
    Returns: typical remaining duration, historical spread, pace and tail evidence.
    """
    print(f"rates={rates} remaining={remaining} done={done} spent={spent} active={active}")
    unit_rate = median(rates)
    # Two historical actions temper noisy early throughput. Current progress
    # gradually earns more weight; elapsed idle time never reaches this input.
    completed_active = max(0, active - spent) if active is not None else 0
    pace = ((2 * unit_rate + completed_active) / (2 + done) / unit_rate
            if done and completed_active > 0 else 1.0)
    scaled = [rate * pace for rate in rates]
    if spent >= max(scaled):
        # An unfinished action already costs at least this much. Treat that
        # elapsed duration as censored evidence rather than renewing a fixed
        # short residual forever. Unknown prior actions do not earn pace weight.
        known_done = done if active is not None else 0
        censored_rate = (2 * unit_rate + completed_active + spent) / (3 + known_done)
        pace = max(pace, censored_rate / unit_rate)
        scaled = [value * pace for value in rates]
    rate = median(scaled)
    if len(scaled) == 1:  # Current throughput has no historical distribution.
        lower, upper = 0.0, rate
    else:
        lower, _, upper = quantiles(scaled, n=4, method='inclusive')
    residual = rate - spent
    tail = False
    if residual <= 0:
        survivors = [value - spent for value in scaled if value > spent]
        if len(survivors) >= MIN_SAMPLES:
            residual = median(survivors)
            low_residual, _, high_residual = quantiles(survivors, n=4, method='inclusive')
        else:
            # There is insufficient tail evidence to promise an imminent finish.
            # Renew by a measured typical action and expose the uncertainty.
            residual, low_residual, high_residual = rate, 0.0, max(upper, spent)
            tail = True
    else:
        low_residual, high_residual = max(0, lower - spent), max(residual, upper - spent)
    result = {'baseline_remaining_seconds': residual + (remaining - 1) * rate,
              'unit_rate': unit_rate, 'pace_multiplier': pace, 'tail_exceeded': tail,
              'lower_seconds': low_residual + (remaining - 1) * lower,
              'upper_seconds': high_residual + (remaining - 1) * upper}
    print(result)
    return result


def _timing_actions(progress: WorkflowProgress) -> list[dict[str, Any]]:
    """Map measured actions to stable phase and cycle owners in execution order.

    Parameters: progress - parsed workflow phases, skips and concrete actions.
    Returns: actionable timing owners and statuses, including unexpanded outer phases.
    """
    print(f"progress=<private workflow>")
    result = []
    roles = workflow_code_roles([s for s in progress.microsteps
                                 if s.phase == 'Write code' and is_code_stage(s.stage)])
    for phase, status in progress.tasks:
        if status == 'skipped' and phase not in progress.unreported:
            continue
        steps = [step for step in progress.microsteps if step.phase == phase]
        for step in steps:
            if step.status != 'skipped':
                role = roles.get(step.step)
                owner = f'{phase}/{HISTORY_STAGES.get(role, role)}' if role else phase
                result.append({'step': step.step, 'owner': owner, 'feature': step.feature,
                               'status': step.status})
        if not steps and status != 'skipped':
            result.append({'step': None, 'owner': phase, 'feature': '', 'status': status})
    print(result)
    return result


def _stage_remaining(actions: list[dict[str, Any]], profiles: dict[str, list[float]],
                     fallback: list[float], spent: float, active: float | None,
                     completed: int) -> dict[str, Any]:
    """Weight remaining work and live pace by measured stage costs.

    Parameters: actions - ordered timing owners and statuses; profiles - sufficient independent stage cohorts;
        fallback - historical average action rates; spent - active time in the current action;
        active - observed active span, or None; completed - actions completed in that span.
    Returns: typical residual, conservative historical spread, pace and per-action forecast metadata.
    """
    print(f"actions={actions} profiles={profiles} fallback={fallback} spent={spent} active={active} completed={completed}")
    # Summing per-owner upper quartiles compounds pessimism across actions;
    # the typical cost is the point forecast and the spread carries the risk.
    targets = [median(profiles[action['owner']])
               if action['owner'] in profiles else median(fallback) for action in actions]
    observed = [(action['owner'], target) for action, target in zip(actions, targets)
                if action['status'] == 'complete']
    span = observed[-completed:] if completed > 0 else []
    # An unknown fast test cannot prove that measured implementation work will
    # run faster. Its elapsed time has no reliable stage cost to compare with.
    expected = sum(target for _, target in span) if all(owner in profiles for owner, _ in span) else 0
    completed_active = max(0, active - spent) if active is not None else 0
    prior = 2 * median(fallback)
    pace = (prior + completed_active) / (prior + expected) if expected and completed_active > 0 else 1.0
    pending = [(action, target) for action, target in zip(actions, targets)
               if action['status'] in {'pending', 'in_progress'}]
    first = pending[0][0]
    current = _adaptive_remaining([rate * pace for rate in profiles.get(first['owner'], fallback)],
                                  1, 0, spent, None)
    predictions = []
    lower, upper = 0.0, 0.0
    for index, (action, target) in enumerate(pending):
        if index == 0:
            seconds = current['baseline_remaining_seconds']
            lo, hi = current['lower_seconds'], current['upper_seconds']
        else:
            multiplier = pace * (current['pace_multiplier'] if action['owner'] == first['owner'] else 1)
            rates = [value * multiplier for value in profiles.get(action['owner'], fallback)]
            lo, _, hi = quantiles(rates, n=4, method='inclusive')
            if action['owner'] in profiles:
                hi = max(rates)
            seconds = target * multiplier
        predictions.append({**action, 'seconds': seconds, 'stage_measured': action['owner'] in profiles})
        lower += lo
        upper += hi
    remaining = sum(row['seconds'] for row in predictions)
    result = {'baseline_remaining_seconds': remaining,
              'unit_rate': sum(target for _, target in pending) / len(pending),
              'pace_multiplier': pace, 'tail_exceeded': current['tail_exceeded'],
              'lower_seconds': lower, 'upper_seconds': max(remaining, upper),
              'estimated_total_baseline_seconds': sum(targets) * pace,
              'action_estimates': predictions}
    print(result)
    return result


def _progress_bucket(done: int, total: int) -> str:
    """Separate starting, early, middle, late and final-action outcomes.

    Parameters: done - completed actions; total - actionable plan size.
    Returns: the empirical calibration bucket.
    """
    print(f"done={done} total={total}")
    result = ('early' if done == 0 else 'last' if total - done <= 1 else
              'first third' if done * 3 < total else
              'last third' if done * 3 >= total * 2 else 'middle')
    print(result)
    return result


def _feature_estimates(progress: WorkflowProgress, estimate: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Forecast the current feature through delivery using measured stages or average pace.

    Parameters: progress - measured plan; estimate - whole-workflow timing and pace.
    Returns: approximate remaining active time for the current feature, or no forecast.
    """
    print(f"progress=<private workflow> estimate={estimate}")
    cycles = [step for step in progress.microsteps
              if step.phase == 'Write code' and is_code_stage(step.stage)]
    current = workflow_current_code_step(cycles) if progress.stage == 'Write code' else None
    if current is None or estimate['status'] != 'estimated':
        print({})
        return {}
    remaining = sum(step.feature == current.feature and step.status in {'pending', 'in_progress'}
                    for step in cycles)
    if estimate.get('action_estimates'):
        raw = sum(action['seconds'] for action in estimate['action_estimates']
                  if action['feature'] == current.feature)
    else:
        rate = estimate['unit_rate'] * estimate['pace_multiplier']
        # Other features/documentation remain outside this feature's horizon.
        raw = estimate['baseline_remaining_seconds'] - (estimate['remaining_steps'] - remaining) * rate
    seconds = min(estimate['remaining_seconds'], max(0, math.ceil(raw * estimate['calibration_multiplier'])))
    result = {current.feature: {'status': 'estimated', 'remaining_seconds': seconds,
                               'remaining_steps': remaining, 'label': f'~{_seconds_label(seconds)} left',
                               'basis': ('measured workflow stages' if estimate.get('action_estimates')
                                         else 'apportioned workflow pace'), 'confidence': estimate['confidence']}}
    print(result)
    return result


class TaskTimeHistory:
    """Persist independent completed-task samples and live timing observations."""

    def __init__(self, state_dir: Path, *, timeout: float = 0.2):
        """Locate the local history without opening user notes.

        Parameters: self - store instance; state_dir - ACC state directory;
            timeout - SQLite lock wait in seconds.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} state_dir={state_dir} timeout={timeout}")
        self.timeout = timeout
        self.path = Path(state_dir) / HISTORY_FILENAME
        self._batching = False
        self._shared: sqlite3.Connection | None = None
        print(None)

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Share one connection between the calls made inside this block.

        Opening checks the whole schema and closing flushes to disk, which is
        too slow to repeat for every session. Commits inside the block reach the
        disk together when it ends.

        Parameters: self - store instance.
        Returns: a context without a value.
        """
        print(f"self={object.__repr__(self)}")
        self._batching = True
        try:
            yield
        finally:
            self._batching = False
            shared, self._shared = self._shared, None
            if shared is not None:
                shared.close()
            print(None)

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        """Provide the shared connection of a batch, or one for this call only.

        Parameters: self - store instance.
        Returns: a context that yields the connection.
        """
        print(f"self={object.__repr__(self)}")
        if not self._batching:
            with closing(self._connect()) as connection:
                yield connection
        else:
            if self._shared is None:
                self._shared = self._connect()
                self._shared.execute("PRAGMA synchronous=NORMAL")
            yield self._shared
        print(None)

    def _connect(self) -> sqlite3.Connection:
        """Open additive local timing storage with concurrent-reader support.

        Parameters: self - store instance.
        Returns: the caller-owned SQLite connection.
        """
        print(f"self={object.__repr__(self)}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=self.timeout)
        connection.execute('PRAGMA journal_mode=WAL')
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS samples (
                sample_key TEXT PRIMARY KEY, project TEXT, kind TEXT, model TEXT,
                seconds REAL, units INTEGER, recorded_at REAL, per_task INTEGER);
            CREATE TABLE IF NOT EXISTS observations (
                session TEXT PRIMARY KEY, scope TEXT, last_at REAL, working INTEGER,
                active REAL, step_active REAL, done INTEGER, covered INTEGER);
            CREATE TABLE IF NOT EXISTS forecasts (
                task_key TEXT, done INTEGER, bucket TEXT, project TEXT, kind TEXT,
                model TEXT, effort TEXT, active REAL, raw_seconds REAL,
                unit_rate REAL, actual_seconds REAL, recorded_at REAL,
                PRIMARY KEY(task_key, done));
            CREATE TABLE IF NOT EXISTS stage_samples (
                task_key TEXT, action_index INTEGER, owner TEXT, seconds REAL,
                project TEXT, kind TEXT, model TEXT, effort TEXT, recorded_at REAL,
                verified INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(task_key, action_index));
        """)
        for table, column, definition in (
                ('samples', 'effort', "TEXT NOT NULL DEFAULT ''"),
                ('observations', 'dimension_key', "TEXT NOT NULL DEFAULT ''"),
                ('observations', 'pace_done', 'INTEGER NOT NULL DEFAULT -1'),
                ('observations', 'pace_active', 'REAL NOT NULL DEFAULT 0'),
                ('observations', 'stage_layout', "TEXT NOT NULL DEFAULT ''"),
                ('observations', 'step_known', 'INTEGER NOT NULL DEFAULT 0'),
                ('forecasts', 'history_kind', "TEXT NOT NULL DEFAULT ''"),
                ('forecasts', 'predicted_seconds', 'REAL'),
                ('forecasts', 'total_steps', 'INTEGER')):
            if column not in {r['name'] for r in connection.execute(f'PRAGMA table_info({table})')}:
                try:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                except sqlite3.OperationalError:
                    if column not in {r['name'] for r in connection.execute(f'PRAGMA table_info({table})')}:
                        raise
        print(connection)
        return connection

    def record_completed(self, key: str, *, seconds: float, units: int,
                         project: str = '', kind: str = '', model: str = '', effort: str = '', per_task: bool = False) -> bool:
        """Add one unique measured sample, leaving history intact on invalid input.

        Parameters: self - timing store; key - sample identity; seconds - active duration;
            units - number of actions; project - project path; kind - harness; model - model id;
            effort - reasoning level; per_task - whether the duration is a legacy task total.
        Returns: whether a new sample was stored.
        """
        print(f"self={self} key={key} seconds={seconds} units={units} project={project} "
              f"kind={kind} model={model} effort={effort} per_task={per_task}", file=sys.stderr)
        if not key.strip() or not math.isfinite(seconds) or seconds <= 0 or units <= 0:
            raise ValueError('A sample needs an id, positive finite seconds and action count')
        with self._open() as db, db:
            cursor = db.execute('INSERT OR IGNORE INTO samples '
                                '(sample_key, project, kind, model, seconds, units, recorded_at, per_task, effort) '
                                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                (key, project, kind, model, seconds, units,
                                 datetime.now(timezone.utc).timestamp(), int(per_task), effort.strip().lower()))
            # Keep a bounded recent calibration cohort, not an unbounded task archive.
            db.execute('DELETE FROM samples WHERE sample_key NOT IN '
                       '(SELECT sample_key FROM samples ORDER BY recorded_at DESC LIMIT 2000)')
            result = bool(cursor.rowcount)
            print(result, file=sys.stderr)
            return result

    def _calibration(self, *, project: str, kind: str, model: str, effort: str,
                     bucket: str, unit_rate: float, history_kind: str) -> tuple[float, int]:
        """Learn a conservative residual correction with one vote per completed task.

        Parameters: self - store instance; project - project identity; kind - harness;
            model - model identity; effort - reasoning effort; bucket - progress cohort;
            unit_rate - current historical rate in its original units;
            history_kind - whole-task or microstep calibration units.
        Returns: upper-quartile correction multiplier and independent task count.
        """
        print(f"self={object.__repr__(self)} project={project} kind={kind} model={model} effort={effort} bucket={bucket} unit_rate={unit_rate} history_kind={history_kind}")
        with self._open() as db:
            rows = list(db.execute('SELECT f.*, s.units AS sample_units, s.per_task AS sample_per_task '
                                   'FROM forecasts f LEFT JOIN samples s ON s.sample_key=f.task_key '
                                   'WHERE f.history_kind=? AND f.actual_seconds>0 '
                                   'ORDER BY f.recorded_at DESC LIMIT 2000', (history_kind,)))
        # Old rows lack plan size. Recover it only from the same completed
        # microstep sample; legacy totals and unobserved suffixes cannot prove it.
        rows = [row for row in rows if (
            _progress_bucket(row['done'], row['total_steps'] or row['sample_units'])
            if row['total_steps'] or (row['sample_units'] and not row['sample_per_task'])
            else row['bucket'] if row['bucket'] in {'early', 'last'} else ''
        ) == bucket]
        _, cohort = _matching_cohort(rows, project, kind, model, effort, independent_key='task_key')
        by_task: dict[str, list[float]] = {}
        for row in cohort:
            # Normalize by the original historical rate. Otherwise improving
            # the raw sample median and correcting its old error counts drift twice.
            value = row['actual_seconds'] * row['unit_rate'] / row['raw_seconds']
            if math.isfinite(value) and value > 0:
                by_task.setdefault(row['task_key'], []).append(value)
        votes = [median(values) for values in by_task.values()]
        # A median targets the middle outcome: about half of comparable tasks
        # can take longer. Prefer the upper quartile for completion planning.
        result = (quantiles(votes, n=4, method='inclusive')[2] / unit_rate
                  if len(votes) >= MIN_SAMPLES else 1.0, len(votes))
        print(result)
        return result

    def _record_forecast(self, task_key: str, done: int, total: int, active: float,
                         result: dict[str, Any], *, project: str, kind: str,
                         model: str, effort: str) -> None:
        """Save progress-change forecasts or finalize their measured outcomes.

        Parameters: self - store instance; task_key - completed-sample identity;
            done - completed actions; total - plan action count; active - measured clock;
            result - empirical estimate; project - project identity; kind - harness;
            model - model identity; effort - reasoning selector.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} task_key={task_key} done={done} total={total} active={active} result={result} project={project} kind={kind} model={model} effort={effort}")
        with self._open() as db, db:
            if result['status'] == 'complete':
                db.execute('UPDATE forecasts SET actual_seconds=max(0, ?-active) '
                           'WHERE task_key=? AND actual_seconds IS NULL', (active, task_key))
            elif result['status'] == 'estimated':
                db.execute('INSERT OR IGNORE INTO forecasts '
                           '(task_key,done,bucket,project,kind,model,effort,active,raw_seconds,unit_rate,recorded_at,history_kind,predicted_seconds,total_steps) '
                           'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (task_key, done, _progress_bucket(done, total), project, kind, model,
                            effort.strip().lower(), active, result['baseline_remaining_seconds'],
                            result['unit_rate'] * (total if result['history_kind'] == 'task totals' else 1),
                            datetime.now(timezone.utc).timestamp(), result['history_kind'],
                            result['remaining_seconds'], total))
            db.execute('DELETE FROM forecasts WHERE rowid NOT IN '
                       '(SELECT rowid FROM forecasts ORDER BY recorded_at DESC LIMIT 2000)')
        print(None)

    def estimate(self, progress: WorkflowProgress, *, project: str = '', kind: str = '',
                 model: str = '', effort: str = '', current_step_seconds: float = 0,
                 observed_active_seconds: float | None = None,
                 observed_completed_steps: int | None = None) -> dict[str, Any]:
        """Forecast remaining active work from history, measured pace and residual errors.

        Thin wrapper delegating to _estimate_impl.
        Parameters: self - timing store; progress - workflow; project - project path;
            kind - harness; model - model id; effort - reasoning level;
            current_step_seconds - active time on the current action;
            observed_active_seconds - measured active span or None;
            observed_completed_steps - actions completed in that span or None.
        Returns: the _estimate_impl result.
        """
        print(f"self={self}, progress=<private workflow>, project={project}, kind={kind}, model={model}, effort={effort}, current_step_seconds={current_step_seconds}, observed_active_seconds={observed_active_seconds}, observed_completed_steps={observed_completed_steps}", file=sys.stderr)
        _result = self._estimate_impl(progress, project=project, kind=kind, model=model, effort=effort, current_step_seconds=current_step_seconds, observed_active_seconds=observed_active_seconds, observed_completed_steps=observed_completed_steps)
        print(_result, file=sys.stderr)
        return _result

    def _estimate_impl(self, progress: WorkflowProgress, *, project: str = '', kind: str = '',
                 model: str = '', effort: str = '', current_step_seconds: float = 0,
                 observed_active_seconds: float | None = None,
                 observed_completed_steps: int | None = None) -> dict[str, Any]:
        """Forecast remaining active work from history, measured pace and residual errors.

        Parameters: self - store instance; progress - structured workflow; project - project;
            kind - harness; model - model identity; effort - reasoning effort;
            current_step_seconds - current action's active time;
            observed_active_seconds - trustworthy observed active span, or None;
            observed_completed_steps - actions completed in that span, or None.
        Returns: remaining-work estimates from stages, completed tasks or measured live pace,
            with calibration, uncertainty and current-feature metadata.
        """
        print(f"self={object.__repr__(self)} progress=<private workflow> project={project} kind={kind} model={model} effort={effort} current_step_seconds={current_step_seconds} observed_active_seconds={observed_active_seconds} observed_completed_steps={observed_completed_steps}")
        done, total = progress.counts
        effort = effort.strip().lower()
        base = {'remaining_seconds': None, 'estimated_active_seconds': None,
                'lower_seconds': None, 'upper_seconds': None,
                'sample_count': 0, 'basis': '', 'history_kind': '', 'status': 'unavailable', 'label': '',
                'model': model, 'reasoning_effort': effort, 'remaining_steps': max(total - done, 0),
                'total_steps': total, 'method': 'adaptive empirical timing',
                'calibration_sample_count': 0, 'calibration_multiplier': 1.0,
                'calibration_target': 'upper quartile', 'feature_estimates': {},
                'stage_sample_counts': {},
                'pace_multiplier': 1.0, 'pace_sample_steps': 0, 'tail_exceeded': False, 'confidence': 'low'}
        if not total or not progress.microsteps:
            print(base)
            return base
        if _finished(progress):
            result = {**base, 'remaining_seconds': 0, 'status': 'complete', 'label': ''}
            print(result)
            return result
        pace_done = done if observed_completed_steps is None else max(0, observed_completed_steps)
        actions = _timing_actions(progress)
        with self._open() as db:
            rows = list(db.execute('SELECT * FROM samples ORDER BY recorded_at DESC LIMIT 2000'))
            stages = list(db.execute('SELECT * FROM stage_samples WHERE verified=1 ORDER BY recorded_at DESC LIMIT 2000'))
        rates, basis, history_kind, samples = task_rates(rows, total, project, kind, model, effort)
        profiles, counts, stage_rates = stage_profiles(
            stages, set(action['owner'] for action in actions), project, kind, model, effort)
        use_stages = bool(profiles) and done < total
        if not rates and use_stages:
            rates, basis = stage_rates, 'verified stages'
        if not rates:
            rate = live_rate(observed_active_seconds, max(current_step_seconds, 0), pace_done)
            if rate is None:
                result = {**base, 'status': 'learning', 'sample_count': samples, 'stage_sample_counts': counts}
                print(result)
                return result
            rates, basis, history_kind = [rate], 'current workflow', 'live pace'
        if use_stages:
            history_kind = 'workflow stages'
            timing = _stage_remaining(actions, profiles, rates, max(current_step_seconds, 0),
                                      observed_active_seconds, pace_done)
        else:
            timing = _adaptive_remaining(rates, max(total - done, 1), pace_done,
                                         max(current_step_seconds, 0), observed_active_seconds)
        if use_stages or history_kind == 'live pace':
            # Neither stage costs nor live throughput use average-action calibration.
            correction, count = 1.0, 0
        else:
            correction, count = self._calibration(project=project, kind=kind, model=model,
                effort=effort, bucket=_progress_bucket(done, total),
                unit_rate=timing['unit_rate'] * (total if history_kind == 'task totals' else 1),
                history_kind=history_kind)
        seconds = timing['baseline_remaining_seconds'] * correction
        estimated_total = (observed_active_seconds + seconds if observed_active_seconds is not None
                           else timing.get('estimated_total_baseline_seconds',
                                           timing['unit_rate'] * timing['pace_multiplier'] * total) * correction)
        stage_uncertain = use_stages and any(counts.get(action['owner'], 0) < 10 for action in actions
                                             if action['status'] in {'pending', 'in_progress'})
        # The spread describes historical variability, not a guaranteed interval.
        result = {**base, **timing, 'sample_count': samples, 'basis': basis,
                  'history_kind': history_kind, 'stage_sample_counts': counts,
                  'estimated_active_seconds': math.ceil(estimated_total),
                  'calibration_sample_count': count, 'calibration_multiplier': correction,
                  'pace_sample_steps': pace_done if observed_active_seconds is not None else 0,
                  'confidence': 'low' if timing['tail_exceeded'] or samples < 10 or stage_uncertain else 'historical',
                  'status': 'estimated', 'remaining_seconds': math.ceil(seconds),
                  'lower_seconds': math.floor(max(0, timing['lower_seconds'] * correction)),
                  'upper_seconds': math.ceil(max(seconds, timing['upper_seconds'] * correction)),
                  'label': f'~{_seconds_label(seconds)} left'}
        result['feature_estimates'] = _feature_estimates(progress, result)
        print(result)
        return result

    def observe(self, session: str, progress: WorkflowProgress, *, working: bool,
                now: datetime, project: str = '', kind: str = '', model: str = '', effort: str = '', sample_id: str = '',
                run_started_at: datetime | None = None) -> dict[str, Any]:
        """Learn completed outcomes and stage costs only from trustworthy observed intervals.

        Thin wrapper delegating to _observe_impl.
        Parameters: self - timing store; session - observation key; progress - workflow;
            working - active run flag; now - observation time; project - project path;
            kind - harness; model - model id; effort - reasoning level;
            sample_id - native task key; run_started_at - run start or None.
        Returns: the _observe_impl result.
        """
        print(f"self={self}, session={session}, progress=<private workflow>, working={working}, now={now}, project={project}, kind={kind}, model={model}, effort={effort}, sample_id={sample_id}, run_started_at={run_started_at}", file=sys.stderr)
        _result = self._observe_impl(session, progress, working=working, now=now, project=project, kind=kind, model=model, effort=effort, sample_id=sample_id, run_started_at=run_started_at)
        print(_result, file=sys.stderr)
        return _result

    def _observe_impl(self, session: str, progress: WorkflowProgress, *, working: bool,
                now: datetime, project: str = '', kind: str = '', model: str = '', effort: str = '', sample_id: str = '',
                run_started_at: datetime | None = None) -> dict[str, Any]:
        """Learn completed outcomes and stage costs only from trustworthy observed intervals.

        Parameters: self - store instance; session - observation identity; progress - workflow;
            working - actual active-run flag; now - observation time; project - project;
            kind - harness; model - model identity; effort - reasoning effort;
            sample_id - native task identity; run_started_at - known active-run start, or None.
        Returns: the current stage-aware or fallback estimate and measured active seconds.
        """
        print(f"self={object.__repr__(self)} session={session} progress=<private workflow> working={working} now={now} project={project} kind={kind} model={model} effort={effort} sample_id={sample_id} run_started_at={run_started_at}")
        done, total = progress.counts
        if not session or not total or not progress.microsteps:
            result = self.estimate(progress, project=project, kind=kind, model=model, effort=effort)
            print(result)
            return result
        stamp = now.timestamp()
        scope = _identity(progress)
        dimension_key = repr((kind, model, effort.strip().lower()))
        actions = _timing_actions(progress)
        stage_layout = json.dumps([(action['step'], action['owner'], action['feature']) for action in actions])
        task_key = f"history:{sample_id or session}:{scope}"
        with self._open() as db, db:
            previous = db.execute('SELECT * FROM observations WHERE session=?', (session,)).fetchone()
            if (previous is None or previous['scope'] != scope or previous['dimension_key'] != dimension_key
                    or done < previous['done'] or (previous['stage_layout'] and previous['stage_layout'] != stage_layout)):
                initial_gap = stamp - run_started_at.timestamp() if run_started_at else 0
                covered = (working and (done == 0 or (done <= 1 and run_started_at is not None))
                           and 0 <= initial_gap <= MAX_OBSERVATION_GAP)
                active = initial_gap if covered else 0.0
                step_active = 0.0
                step_known = bool(covered and done == 0 and run_started_at is not None)
                if step_known:
                    step_active = active
                pace_done, pace_active = done, 0.0
                if previous is not None:
                    previous_key = f"history:{sample_id or session}:{previous['scope']}"
                    db.execute('DELETE FROM forecasts WHERE task_key=? AND actual_seconds IS NULL',
                               (previous_key,))
                    db.execute('DELETE FROM stage_samples WHERE task_key=? AND verified=0', (previous_key,))
                    # A scope/dimension change or backwards progress invalidates
                    # prior timing. A fresh known suffix may still adapt live pace.
                    covered, active, step_active, step_known = False, 0.0, 0.0, False
            else:
                gap = stamp - previous['last_at']
                covered = bool(previous['covered']) and 0 <= gap <= MAX_OBSERVATION_GAP
                active = previous['active']
                step_active = previous['step_active']
                step_known = bool(previous['step_known'])
                pace_done = previous['pace_done'] if previous['pace_done'] >= 0 else previous['done']
                pace_active = previous['pace_active']
                if gap < 0 or (previous['working'] and gap > MAX_OBSERVATION_GAP):
                    current_key = f"history:{sample_id or session}:{scope}"
                    db.execute('DELETE FROM forecasts WHERE task_key=? AND actual_seconds IS NULL',
                               (current_key,))
                    db.execute('DELETE FROM stage_samples WHERE task_key=? AND verified=0', (current_key,))
                    pace_done, pace_active, step_active = done, 0.0, 0.0
                    step_known = False
                if previous['working'] and 0 <= gap <= MAX_OBSERVATION_GAP:
                    active += gap
                    pace_active += gap
                    step_active += gap
                if done != previous['done']:
                    index = previous['done']
                    sequential = all(action['status'] == 'complete' for action in actions[:done])
                    if (step_known and 0 <= gap <= MAX_OBSERVATION_GAP and done == index + 1
                            and sequential and step_active > 0 and previous['stage_layout'] == stage_layout):
                        db.execute('INSERT OR IGNORE INTO stage_samples '
                                   '(task_key,action_index,owner,seconds,project,kind,model,effort,recorded_at) '
                                   'VALUES (?,?,?,?,?,?,?,?,?)',
                                   (task_key, index, actions[index]['owner'], step_active, project, kind, model,
                                    effort.strip().lower(), stamp))
                    step_known = bool(0 <= gap <= MAX_OBSERVATION_GAP and done > index and sequential)
                    step_active = 0.0
                if not previous['working'] and gap >= 0:
                    covered = bool(previous['covered'])
            db.execute('INSERT OR REPLACE INTO observations '
                       '(session, scope, last_at, working, active, step_active, done, covered, dimension_key, pace_done, pace_active,stage_layout,step_known) '
                       'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       (session, scope, stamp, int(working), active, step_active, done, int(covered),
                        dimension_key, pace_done, pace_active, stage_layout, int(step_known)))
            if _finished(progress):
                db.execute('UPDATE stage_samples SET verified=1 WHERE task_key=?', (task_key,))
            db.execute('DELETE FROM stage_samples WHERE rowid NOT IN '
                       '(SELECT rowid FROM stage_samples ORDER BY recorded_at DESC LIMIT 2000)')
        if _finished(progress) and covered and active > 0:
            self.record_completed(task_key, seconds=active, units=total,
                                  project=project, kind=kind, model=model, effort=effort)
        result = {**self.estimate(progress, project=project, kind=kind, model=model, effort=effort,
                                 current_step_seconds=step_active,
                                 observed_active_seconds=active if covered else pace_active,
                                 observed_completed_steps=done if covered else done - pace_done),
                  'observed_active_seconds': active}
        # A remaining-time outcome needs coverage from prediction to finish,
        # even when earlier task time was missed. Unknown gaps discard pending
        # predictions above; the new measured suffix may then learn independently.
        self._record_forecast(task_key, done, total, active, result,
                              project=project, kind=kind, model=model, effort=effort)
        print(result)
        return result

    def active_seconds(self, session: str, progress: WorkflowProgress) -> float:
        """Read active time for the current scope without altering it."""
        with self._open() as db:
            row = db.execute('SELECT active FROM observations WHERE session=? AND scope=?',
                             (session, _identity(progress))).fetchone()
        return row['active'] if row else 0.0

    def _repair_antigravity_stage_efforts(self) -> None:
        """Backfill effort tiers on legacy Antigravity stage samples recorded without effort.

        Parameters: self - timing store instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        with self._open() as db, db:
            models = [row['model'] for row in db.execute(
                "SELECT DISTINCT model FROM stage_samples WHERE kind='antigravity' AND effort=''"
            )]
            for model in models:
                _, effort = split_model_effort('antigravity', model)
                if effort:
                    db.execute(
                        "UPDATE stage_samples SET effort=? WHERE kind='antigravity' AND model=? AND effort=''",
                        (effort, model),
                    )
        print(None, file=sys.stderr)

    def backfill(self, registry: list[dict[str, Any]], *,
                 interval_reader: Callable | None = None,
                 stop: Callable[[], bool] = lambda: False) -> int:
        """Import confirmed native work intervals for completed private plans once.

        Vibe requires a matching completed native turn and uses its recorded
        model, reasoning level and wait-adjusted active intervals.
        Claude uses its finished turn durations and the model and effort
        recorded on its own replies.
        Antigravity uses its finished active status-journal spans and the
        native model slug and split effort recorded on its planner replies.
        Clamp intervals and model/effort contexts to the current submission
        through final plan edit; use conversation creation only without a
        submission checkpoint. Earlier and later conversation work is excluded.
        Legacy shared plans cannot establish historical session ownership.

        Parameters: self - timing store; registry - registered sessions;
            interval_reader - Codex-family interval reader, or None for the native reader;
            stop - cancellation callback checked between session imports.
        Returns: number of newly imported task samples; existing measurements stay unchanged.
            Legacy model/effort labels may still be enriched from confirmed task context.
        """
        # Registry identity avoids exposing native provider launch environments.
        print(f"self={object.__repr__(self)} registry={object.__repr__(registry)} interval_reader={interval_reader} stop={stop}")
        from session_prompt_history import CODEX_TRANSCRIPT_KINDS, _codex_work_intervals
        self._repair_antigravity_stage_efforts()
        if interval_reader is None:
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
            if row.get('kind') not in {'vibe', 'claude', 'antigravity', *CODEX_TRANSCRIPT_KINDS}:
                continue
            key = f"history:{row.get('runtime_session_id') or row.get('id')}:{_identity(progress)}"
            with self._open() as db:
                existing = db.execute('SELECT * FROM samples WHERE sample_key=?', (key,)).fetchone()
            if existing is not None and existing['effort']:
                continue
            try:
                cutoff = datetime.fromtimestamp(source.stat().st_mtime, timezone.utc)
                started = datetime.fromisoformat(str(row.get('created_at') or '').replace('Z', '+00:00'))
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                request = read_workflow_request(source)
                requested = request.get('requested_at_ns')
                if requested:
                    started = max(started, datetime.fromtimestamp(requested / 1_000_000_000, timezone.utc))
                measurement = _task_measurement(row, request.get('turn_id', ''), started, cutoff,
                                                interval_reader if existing is None else None,
                                                state_dir=self.path.parent)
                if measurement is None:
                    continue
                (model, effort), intervals = measurement
                if existing is not None:
                    if effort:
                        with self._open() as db, db:
                            db.execute('UPDATE samples SET model=?, effort=? WHERE sample_key=?', (model, effort, key))
                    continue
                seconds = measured_seconds(intervals, started, cutoff)
                if seconds <= 0:
                    continue
                imported += self.record_completed(key, seconds=seconds, units=progress.counts[1] if progress.microsteps else 1,
                           per_task=not bool(progress.microsteps),
                           project=str(row.get('project_path') or ''), kind=str(row.get('kind') or ''),
                           model=model, effort=effort)
            except (OSError, ValueError, TypeError):
                continue
        print(imported)
        return imported


def read_plan_estimate(source: str | Path) -> dict[str, Any]:
    """Read the publisher's estimate for exactly this plan; never write from UI."""
    state = Path(os.environ.get('ACC_TRACKER_STATE_DIR',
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
    """Add workflow estimates using the actual task clock rather than goal age.

    Parameters: snapshot - published rows; registry - session metadata;
        state_dir - tracker storage; now - current UTC observation time.
    Returns: None.
    """
    print(f"snapshot={object.__repr__(snapshot)} registry={object.__repr__(registry)} state_dir={state_dir} now={now}")
    previous_at, cached = _ESTIMATE_TICKS.get(state_dir, (float('-inf'), {}))
    refresh = now.timestamp() - previous_at >= 1 or now.timestamp() < previous_at
    rows_by_tmux = {str(row.get('tmux_name') or ''): row for row in registry}
    history = TaskTimeHistory(state_dir)
    estimates: dict[str, Any] = {}
    live_cache = {}
    with history.batch():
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
            model, effort = task_time_dimensions(row)
            effort = str(status.get('reasoning_effort') or effort).strip().lower()
            if row.get('kind') == 'vibe':
                from session_prompt_history import vibe_session_effort, vibe_session_model
                model = model or vibe_session_model(row)
                preset = vibe_model_preset(model)
                if preset:
                    model = preset[3]  # Completed turns store the provider id.
                effort = effort or vibe_session_effort(row)
            elif row.get('kind') == 'claude':
                from session_prompt_history_claude_timing import claude_live_selectors
                try:
                    native_model, native_effort = claude_live_selectors(row)
                except OSError:
                    native_model, native_effort = '', ''
                # Launch aliases such as ``opus`` never match recorded model ids.
                model, effort = native_model or model, native_effort or effort
            elif row.get('kind') == 'antigravity':
                from session_prompt_history_antigravity_timing import antigravity_live_selectors
                try:
                    native_model, native_effort = antigravity_live_selectors(row)
                except OSError:
                    native_model, native_effort = '', ''
                # Bare launches, display labels and mid-session switches resolve from native replies.
                model, effort = native_model or model, native_effort or effort
            identity = (scope, progress.counts, progress.stage, bool(status.get('run_active')), model, effort)
            saved = cached.get(name)
            if not refresh and saved and saved[0] == identity:
                result = saved[1]
            else:
                fields = dict(project=str(row.get('project_path') or ''), kind=str(row.get('kind') or ''),
                              model=model, effort=effort)
                start = status.get('task_started_at') or status.get('run_started_at')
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
    print(None)
