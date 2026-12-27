"""Learn active task time per structured-plan action in ACC's local state.

Only completed private workflows with trustworthy timing train the estimator.
SQLite owns calibration and live observations; notes documents are never opened.
Historical transcript scanning runs separately from the lifecycle publisher.
"""

from __future__ import annotations
import sys

import hashlib
import json
import logging
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import acc_native
from agent_workflow_status import (WorkflowProgress, assigned_workflow_path, read_workflow_progress, read_workflow_request,
                                   workflow_current_code_step, workflow_code_roles, is_code_stage)
from agent_model_catalog import split_model_effort, vibe_model_preset

logger = logging.getLogger(__name__)

# Saved samples used these IDs before the cycle gained testing and debugging.
HISTORY_STAGES = {'tests': '3.1', 'code': '3.2', 'commit': '3.3'}
# Do not keep this open with Python's sqlite3 in a process that calls the library: the two
# SQLite copies would drop each other's file locks.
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
    """Use exact transcript turn contexts; exclude mixed-model/effort tasks.
    Parameters: row - launch metadata; started - window start; cutoff - final plan edit.
    Returns: one model and effort pair or None for mixed tasks.
    """
    print(f"row=<private> started={started} cutoff={cutoff}", file=sys.stderr)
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
    result = None if len(recorded) > 1 else next(iter(recorded)) if recorded else task_time_dimensions(row)
    print(result, file=sys.stderr)
    return result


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
    print(f"row=<private session> turn_id=<private> started={started} cutoff={cutoff} "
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


def measured_seconds(intervals, started: datetime, cutoff: datetime) -> float:
    """Clip confirmed active intervals to this request and merge overlapping evidence.

    Parameters: intervals - native UTC start/end pairs; started - request boundary;
        cutoff - last plan edit.
    Returns: non-overlapping active seconds in the workflow window.
    """
    print(f"intervals={intervals} started={started} cutoff={cutoff}", file=sys.stderr)
    seconds = 0.0
    cursor = started
    for start, end in sorted(intervals):
        start, end = max(start, cursor), min(end, cutoff)
        if end > start:
            seconds += (end - start).total_seconds()
            cursor = end
    print(seconds, file=sys.stderr)
    return seconds


def _plan_facts(progress: WorkflowProgress) -> dict[str, Any]:
    """Reduce a plan to what the native library needs to time it.

    Parameters: progress - parsed plan with private action text.
    Returns: counts, timed actions and the current feature, without action text.
    """
    print("progress=<private workflow>", file=sys.stderr)
    done, total = progress.counts
    actions = _timing_actions(progress)
    cycles = [step for step in progress.microsteps
              if step.phase == 'Write code' and is_code_stage(step.stage)]
    current = workflow_current_code_step(cycles) if progress.stage == 'Write code' else None
    feature = current and {'name': current.feature, 'remaining': sum(
        step.feature == current.feature and step.status in {'pending', 'in_progress'} for step in cycles)}
    result = {'scope': _identity(progress), 'done': done, 'total': total, 'finished': _finished(progress),
              'has_steps': bool(progress.microsteps), 'actions': actions, 'feature': feature,
              'layout': json.dumps([(action['step'], action['owner'], action['feature']) for action in actions])}
    print(f"done={done} total={total}", file=sys.stderr)
    return result


def _labels(project: str, kind: str, model: str, effort: str) -> dict[str, str]:
    """Name what must match before one task predicts another.

    Parameters: project - project path; kind - harness; model - model identity; effort - reasoning effort.
    Returns: the labels with a normalized effort.
    """
    print(f"project={project} kind={kind} model={model} effort={effort}", file=sys.stderr)
    result = {'project': project, 'kind': kind, 'model': model, 'effort': effort.strip().lower()}
    print(result, file=sys.stderr)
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
        print(None)

    def _native(self, **work: Any) -> Any:
        """Let the native library read or change the history.

        Parameters: self - store instance; work - one operation name with its arguments.
        Returns: the operation's result; raises OSError when the history is unavailable.
        """
        print(f"self={object.__repr__(self)} work={sorted(work)}", file=sys.stderr)
        try:
            result = acc_native.call(logger, 'task_time', path=str(self.path), timeout=self.timeout, work=work)
        except RuntimeError as exc:
            raise OSError(str(exc)) from exc
        print(f"result={type(result).__name__}", file=sys.stderr)
        return result

    def record_completed(self, key: str, *, seconds: float, units: int,
                         project: str = '', kind: str = '', model: str = '', effort: str = '', per_task: bool = False) -> bool:
        """Add one unique measured sample, leaving history intact on invalid input.

        Parameters: self - timing store; key - sample identity; seconds - active duration;
            units - number of actions; project - project path; kind - harness; model - model id;
            effort - reasoning level; per_task - whether the duration is a legacy task total.
        Returns: whether a new sample was stored.
        """
        print(f"self={object.__repr__(self)} key=<private> seconds={seconds} units={units} project={project} "
              f"kind={kind} model={model} effort={effort} per_task={per_task}", file=sys.stderr)
        if not key.strip() or not math.isfinite(seconds) or seconds <= 0 or units <= 0:
            raise ValueError('A sample needs an id, positive finite seconds and action count')
        result = self._native(record={'key': key, 'seconds': seconds, 'units': units, 'per_task': bool(per_task),
                                      'labels': _labels(project, kind, model, effort)})
        print(result, file=sys.stderr)
        return result

    def estimate(self, progress: WorkflowProgress, *, project: str = '', kind: str = '',
                 model: str = '', effort: str = '', current_step_seconds: float = 0,
                 observed_active_seconds: float | None = None,
                 observed_completed_steps: int | None = None) -> dict[str, Any]:
        """Forecast the remaining active work of a plan without learning from it.

        Parameters: self - timing store; progress - workflow; project - project path;
            kind - harness; model - model id; effort - reasoning level;
            current_step_seconds - active time in the current action;
            observed_active_seconds - trustworthy observed active span, or None;
            observed_completed_steps - actions completed in that span, or None for all.
        Returns: the estimate, its uncertainty and the current feature's share.
        """
        print(f"self={object.__repr__(self)} progress=<private workflow> project={project} kind={kind} "
              f"model={model} effort={effort} current_step_seconds={current_step_seconds} "
              f"observed_active_seconds={observed_active_seconds} "
              f"observed_completed_steps={observed_completed_steps}", file=sys.stderr)
        task = self.task(progress, project=project, kind=kind, model=model, effort=effort)
        completed = progress.counts[0] if observed_completed_steps is None else observed_completed_steps
        task['seen'] = {'step': current_step_seconds, 'active': observed_active_seconds, 'completed': completed}
        result = self.estimate_all([task])[0]
        print(result, file=sys.stderr)
        return result

    def observe(self, session: str, progress: WorkflowProgress, *, working: bool,
                now: datetime, project: str = '', kind: str = '', model: str = '', effort: str = '', sample_id: str = '',
                run_started_at: datetime | None = None) -> dict[str, Any]:
        """Learn completed outcomes and stage costs only from trustworthy observed intervals.

        Parameters: self - timing store; session - observation key; progress - workflow;
            working - active run flag; now - observation time; project - project path;
            kind - harness; model - model id; effort - reasoning level;
            sample_id - native task key; run_started_at - run start or None.
        Returns: the current estimate and measured active seconds.
        """
        print(f"self={object.__repr__(self)} session=<private> progress=<private workflow> working={working} "
              f"now={now} project={project} kind={kind} model={model} effort={effort} sample_id=<private> "
              f"run_started_at={run_started_at}", file=sys.stderr)
        result = self.estimate_all([self.task(
            progress, project=project, kind=kind, model=model, effort=effort, session=session, working=working,
            now=now, sample_id=sample_id, run_started_at=run_started_at)])[0]
        print(result, file=sys.stderr)
        return result

    @staticmethod
    def task(progress: WorkflowProgress, *, project: str, kind: str, model: str, effort: str,
             session: str | None = None, working: bool = False, now: datetime | None = None,
             sample_id: str = '', run_started_at: datetime | None = None) -> dict[str, Any]:
        """Describe one plan for `estimate_all`.

        Parameters: progress - workflow; project - project path; kind - harness; model - model id;
            effort - reasoning level; session - observation key, or None to estimate without learning;
            working - active run flag; now - observation time, required with a session;
            sample_id - native task key; run_started_at - run start or None.
        Returns: the native library's task without private action text.
        """
        print(f"progress=<private workflow> project={project} kind={kind} model={model} effort={effort} "
              f"session=<private> working={working} now={now} sample_id=<private> "
              f"run_started_at={run_started_at}", file=sys.stderr)
        labels = _labels(project, kind, model, effort)
        sight = None if session is None else {
            'session': session, 'sample': sample_id, 'working': working, 'now': now.timestamp(),
            'started': run_started_at.timestamp() if run_started_at else None,
            'dimensions': repr((kind, model, labels['effort']))}
        result = {'plan': _plan_facts(progress), 'labels': labels, 'sight': sight}
        print("result=<private task>", file=sys.stderr)
        return result

    def estimate_all(self, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Estimate several plans while opening the history once.

        Parameters: self - timing store; tasks - results of `task`.
        Returns: one estimate for each task, in the same order.
        """
        print(f"self={object.__repr__(self)} tasks={len(tasks)}", file=sys.stderr)
        result = self._native(estimate=tasks) if tasks else []
        print(f"result={len(result)}", file=sys.stderr)
        return result

    def _repair_antigravity_stage_efforts(self) -> None:
        """Backfill effort tiers on legacy Antigravity stage samples recorded without effort.

        Parameters: self - timing store instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        for model in self._native(unlabelled='antigravity'):
            _, effort = split_model_effort('antigravity', model)
            if effort:
                self._native(label_stages=['antigravity', model, effort])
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
            known_effort = self._native(effort=key)  # None without a sample, empty when unknown.
            if known_effort:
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
                                                interval_reader if known_effort is None else None,
                                                state_dir=self.path.parent)
                if measurement is None:
                    continue
                (model, effort), intervals = measurement
                if known_effort is not None:
                    if effort:
                        self._native(relabel=[key, model, effort])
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
    """Read the publisher's estimate for exactly this plan; never write from UI.
    Parameters: source - plan or project path.
    Returns: published estimate or an empty mapping.
    """
    print(f"source={source}", file=sys.stderr)
    state = Path(os.environ.get('ACC_TRACKER_STATE_DIR',
                                Path.home() / '.local/state/codex-agent-tracker'))
    try:
        raw = json.loads((state / 'agent_status_snapshot.json').read_text(encoding='utf-8'))
        estimates = raw.get('workflow_estimates') if isinstance(raw, dict) else None
        path = Path(source)
        path = path if path.suffix == '.md' else path / 'tmp/workflow.md'
        result = estimates.get(str(path)) if isinstance(estimates, dict) else None
        result = result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        result = {}
    print("result=<published estimate>", file=sys.stderr)
    return result


# One poller owns live observation writes; throttle them independently of 200ms
# lifecycle publication. Readers (Kitty and status-bar consumers) never train.
_ESTIMATE_TICKS: dict[Path, tuple[float, dict[str, Any]]] = {}


def _live_dimensions(row: dict[str, Any], status: dict[str, Any]) -> tuple[str, str]:
    """Read the model and effort a running session uses now.

    Parameters: row - registry metadata; status - the session's published row.
    Returns: the model as completed work records it, and the effort.
    """
    print("row=<private session> status=<private>", file=sys.stderr)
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
    print((model, effort), file=sys.stderr)
    return model, effort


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
    published = []
    tasks = []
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
        model, effort = _live_dimensions(row, status)
        identity = (scope, progress.counts, progress.stage, bool(status.get('run_active')), model, effort)
        saved = cached.get(name)
        result = saved[1] if not refresh and saved and saved[0] == identity else None
        if result is None:
            fields = dict(project=str(row.get('project_path') or ''), kind=str(row.get('kind') or ''),
                          model=model, effort=effort)
            start = status.get('task_started_at') or status.get('run_started_at')
            try:
                started = datetime.fromisoformat(start.replace('Z', '+00:00')) if start else None
            except (TypeError, ValueError, AttributeError):
                started = None
            if source.name != 'workflow.md':
                fields.update(session=name, working=bool(status.get('run_active')), now=now, run_started_at=started,
                              sample_id=str(row.get('runtime_session_id') or row.get('id') or name))
            tasks.append(history.task(progress, **fields))
        published.append((status, source, name, identity, result))
    measured = iter(history.estimate_all(tasks))
    for status, source, name, identity, result in published:
        result = next(measured) if result is None else result
        status['task_time_estimate'] = result
        estimates[str(source)] = result
        live_cache[name] = (identity, result)
    snapshot['workflow_estimates'] = estimates
    _ESTIMATE_TICKS[state_dir] = (now.timestamp() if refresh else previous_at, live_cache)
    print(None)
