"""Read measured phases and per-feature cycles from one launch-project plan.

Wrapped sessions use ``tmp/workflow/<session-id>.md``; legacy sessions use
``tmp/workflow.md``. Readers never rewrite plans or invent progress.
"""

from __future__ import annotations

import fcntl
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

WorkflowTask = tuple[str, str]
PHASE_NAMES = ('Establish worktree', 'Plan', 'Write code', 'Write documentation')
STAGE_LABELS = {'3.1': 'Write tests', '3.2': 'Write code', '3.3': 'Commit'}
STATUSES = frozenset({'pending', 'in_progress', 'complete', 'skipped'})


@dataclass(frozen=True)
class WorkflowMicrostep:
    """One concrete action, optionally identified by feature and numbered stage."""

    step: int
    phase: str
    action: str
    status: str
    evidence: str
    feature: str = ''
    stage: str = ''


def workflow_feature_numbers(cycles: list[WorkflowMicrostep]) -> dict[str, int]:
    """Map distinct feature cycles to their stable displayed major numbers.

    Parameters: cycles - parsed code-cycle rows in plan order.
    Returns: one display number per feature, starting after the two setup phases.
    """
    print(f'cycles={cycles}')
    features = dict.fromkeys(s.feature for s in cycles)
    result = {feature: 3 + index for index, feature in enumerate(features)}
    print(result)
    return result


def workflow_current_code_step(cycles: list[WorkflowMicrostep]) -> WorkflowMicrostep | None:
    """Select the running code-cycle step, falling back to its first pending step.

    Parameters: cycles - accepted code-cycle rows in plan order.
    Returns: the current actionable step, or None when all cycles are finished.
    """
    print(f'cycles={cycles}')
    actionable = [s for s in cycles if s.status in {'in_progress', 'pending'}]
    result = next((s for s in actionable if s.status == 'in_progress'), None)
    result = result or next(iter(actionable), None)
    print(result)
    return result


def _workflow_action_label(phase: str, cycles: list[WorkflowMicrostep]) -> str:
    """Number feature cycles consecutively after the two setup phases.

    Parameters: phase - active outer phase; cycles - accepted code-cycle rows in plan order.
    Returns: current numbered action or the compatible outer phase caption.
    """
    print(f'phase={phase} cycles={cycles}')
    numbers = workflow_feature_numbers(cycles)
    current = workflow_current_code_step(cycles)
    if phase == 'Write code' and current is not None:
        major = numbers[current.feature]
        substep = current.stage.rsplit('.', 1)[1]
        result = f'{major}.{substep} {STAGE_LABELS[current.stage]}'
    elif cycles and phase in PHASE_NAMES:
        major = PHASE_NAMES.index(phase) + 1
        if phase == 'Write documentation':
            major += len(numbers) - 1
        result = f'{major} {phase}'
    else:
        result = phase
    print(result)
    return result


@dataclass(frozen=True)
class WorkflowProgress:
    """A consistent read of phase rows and concrete actions."""

    tasks: tuple[WorkflowTask, ...] = ()
    microsteps: tuple[WorkflowMicrostep, ...] = ()
    awaiting_update: bool = False

    @property
    def stage(self) -> str:
        """Return the active outer phase.

        Parameters: self - measured plan progress.
        Returns: active, pending or completed phase label.
        """
        print(f'self={object.__repr__(self)}')
        result = PHASE_NAMES[0] if self.awaiting_update else workflow_stage(self.tasks)
        print(result)
        return result

    def phase_counts(self, phase: str) -> tuple[int, int]:
        """Count completed and actionable microsteps in one phase.

        Parameters: self - measured plan progress; phase - outer phase name.
        Returns: completed and total actions, excluding skipped rows.
        """
        print(f'self={object.__repr__(self)} phase={phase}')
        steps = [s for s in self.microsteps if s.phase == phase and s.status != 'skipped']
        result = sum(s.status == 'complete' for s in steps), len(steps)
        print(result)
        return result

    @property
    def counts(self) -> tuple[int, int]:
        """Count all enabled actions, using outer rows for legacy phases.

        Parameters: self - measured plan progress.
        Returns: completed and total measured actions.
        """
        print(f'self={object.__repr__(self)}')
        completed = total = 0
        for phase, status in self.tasks:
            if status == 'skipped':
                continue
            if any(s.phase == phase for s in self.microsteps):
                done, count = self.phase_counts(phase)
            else:
                done, count = int(status == 'complete'), 1
            completed += done
            total += count
        result = completed, total
        print(result)
        return result

    @property
    def label(self) -> str:
        """Describe the current numbered action and feature using measured counts.

        Parameters: self - measured plan progress.
        Returns: feature-cycle caption, legacy phase caption, or completed label.
        """
        print(f'self={object.__repr__(self)}')
        if self.awaiting_update:
            result = 'Establish worktree · Awaiting plan'
            print(result)
            return result
        phase = self.stage
        completed, total = self.phase_counts(phase)
        cycles = [s for s in self.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
        label = _workflow_action_label(phase, cycles)
        separator = ' · ' if cycles else ' '
        result = f'{label}{separator}{completed} out of {total}' if total else label
        print(result)
        return result


def _plan_path(source: str | Path) -> Path:
    """Resolve a project directory or explicit session plan.

    Parameters: source - project directory or Markdown file.
    Returns: candidate plan path.
    """
    print(f'source={source}')
    path = Path(source)
    result = path if path.suffix == '.md' else path / 'tmp' / 'workflow.md'
    print(result)
    return result


def workflow_file_signature(source: str | Path) -> tuple:
    """Detect plan and prompt-checkpoint replacement without parsing Markdown.

    Parameters: source - absolute project or session plan path.
    Returns: file identities used to invalidate a display's cached progress.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    identities = []
    for path in (plan, plan.with_suffix('.request.json')):
        try:
            metadata = path.stat()
            identities.append((metadata.st_ino, metadata.st_mtime_ns, metadata.st_size))
        except OSError:
            identities.append(None)
    result = tuple(identities)
    print(result)
    return result


def read_workflow_request_time(source: str | Path) -> int:
    """Read a submission checkpoint without borrowing another session's state.

    Parameters: source - absolute project or private workflow file.
    Returns: latest submission epoch in nanoseconds, or zero without valid metadata.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    result = 0
    try:
        checkpoint = plan.with_suffix('.request.json')
        if checkpoint.stat().st_size <= 4096:
            document = json.loads(checkpoint.read_text(encoding='utf-8'))
            value = document.get('requested_at_ns') if isinstance(document, dict) else None
            if type(value) is int and value > 0:
                result = value
    except (OSError, UnicodeError, ValueError):
        pass
    print(result)
    return result


def record_workflow_request(source: str | Path, submitted_at: float) -> bool:
    """Record accepted prompt time while leaving the agent's plan untouched.

    Parameters: source - private workflow path; submitted_at - actual submission epoch.
    Returns: True when a newer checkpoint was written, otherwise False.
    """
    print(f'source={source} submitted_at={submitted_at}')
    plan = _plan_path(source)
    requested_at_ns = int(submitted_at * 1_000_000_000)
    if not plan.is_absolute():
        print(False)
        return False
    checkpoint = plan.with_suffix('.request.json')
    temporary = checkpoint.with_suffix('.json.tmp')
    try:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        # Hook previews and the scanner share only this tiny UI transaction,
        # never the tracker's long-held lifecycle lock.
        with plan.with_suffix('.request.lock').open('a') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            if requested_at_ns <= read_workflow_request_time(plan):
                print(False)
                return False
            temporary.write_text(json.dumps({'requested_at_ns': requested_at_ns}) + '\n', encoding='utf-8')
            temporary.replace(checkpoint)
    except OSError:
        print(False)
        return False
    print(True)
    return True


def workflow_request_source(row: dict) -> Path | None:
    """Validate the exact assigned private plan before any UI reset.

    Parameters: row - registered session metadata.
    Returns: its assigned private plan, or None for legacy or inconsistent metadata.
    """
    print(f'row={object.__repr__(row)}')
    from agent_task_estimation import workflow_source
    source = workflow_source(row)
    env = row.get('launch_env') or {}
    result = source if (isinstance(env, dict) and source is not None
                        and str(source) == env.get('ACC_WORKFLOW_FILE')
                        and source.name == f"{row.get('id')}.md") else None
    print(result)
    return result


def restart_registered_workflow(row: dict, submitted_at: float, state_dir: Path) -> bool:
    """Advance a UI checkpoint and directly refresh the owning taskbar row.

    Parameters: row - registered session; submitted_at - actual start epoch;
        state_dir - display payload directory.
    Returns: whether the session's checkpoint advanced.
    """
    print(f'row={object.__repr__(row)} submitted_at={submitted_at} state_dir={state_dir}')
    source = workflow_request_source(row)
    result = source is not None and record_workflow_request(source, submitted_at)
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            # A display write cannot affect a native turn or its prompt hook.
            pass
    print(result)
    return result


def parse_native_workflow_event(line: str) -> tuple[str, str, float] | None:
    """Convert a native lifecycle record into a validated UI event.

    Parameters: line - complete native JSONL record.
    Returns: event selector, turn id and start epoch, or None for unrelated/bad records.
    """
    print(f'line={line}')
    result = None
    try:
        item = json.loads(line)
        payload = item.get('payload') if isinstance(item, dict) else None
        if (item.get('type') == 'event_msg' and isinstance(payload, dict)
                and payload.get('type') in {'task_started', 'task_complete', 'turn_aborted'}
                and isinstance(payload.get('turn_id'), str) and payload['turn_id']):
            instant = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
            if instant.tzinfo is not None:
                result = payload['type'], payload['turn_id'], instant.astimezone(timezone.utc).timestamp()
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        pass
    print(result)
    return result


class NativeWorkflowStarts:
    """Read native turn starts for UI purposes without touching lifecycle state."""

    def __init__(self, state_dir: Path):
        """Create independent append cursors for the active registered accounts.

        Parameters: self - observer being initialized; state_dir - display payload directory.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} state_dir={state_dir}')
        self.state_dir = state_dir
        self.cursors: dict[Path, dict] = {}
        print(None)

    def refresh(self, state: dict, rows: list[dict]) -> None:
        """Discover only exact runtime rollouts belonging to registered launchers.

        Parameters: self - independent observer; state - read-only tracker snapshot;
            rows - current session registry.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} state={object.__repr__(state)} rows={object.__repr__(rows)}')
        from session_worktree import _session_files
        features = {a.get('feature_key') for a in state.get('agents', {}).values()
                    if a.get('feature_key') and not a.get('finished_at')}
        retained = set()
        for row in rows:
            env = row.get('launch_env') or {}
            env = env if isinstance(env, dict) else {}
            native = str(row.get('runtime_session_id') or '')
            home = Path(str(env.get('CODEX_HOME') or ''))
            if (row.get('kind') not in {'codex', 'qwen', 'openrouter', 'nvidia', 'api', 'grok'}
                    or env.get('CODEX_AGENT_FEATURE_KEY') not in features or not home.is_absolute()
                    or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', native)
                    or workflow_request_source(row) is None):
                continue
            root = home / 'sessions'
            paths = [p for p, c in self.cursors.items() if c['identity'] == (row['id'], str(home), native)]
            if not paths:
                paths = [Path(p) for p, context in state.get('session_context', {}).items()
                         if context.get('session_id') == native and Path(p).is_relative_to(root)
                         and Path(p).name.endswith(f'{native}.jsonl')]
                paths = paths or _session_files(native, str(home))[:1]
            for path in paths:
                retained.add(path)
                if path not in self.cursors:
                    self.cursors[path] = {'identity': (row['id'], str(home), native),
                        'row': row, 'inode': None, 'offset': 0, 'pending': b'', 'mtime': 0}
                    # A monitor restart may happen long after a missed start.
                    # Use its original time so an already updated plan stays valid.
                    context = state.get('session_context', {}).get(str(path), {})
                    if context.get('turn_id') != context.get('last_completed_turn_id'):
                        event = parse_native_workflow_event(json.dumps({'type': 'event_msg',
                            'timestamp': context.get('task_started_at'), 'payload': {
                            'type': 'task_started', 'turn_id': context.get('turn_id')}}))
                        if event:
                            restart_registered_workflow(row, event[2], self.state_dir)
                self.cursors[path]['row'] = row
        self.cursors = {p: c for p, c in self.cursors.items() if p in retained}
        print(None)

    def poll(self) -> int:
        """Consume appended start records without waiting for process/status scans.

        Parameters: self - observer owning independent file cursors.
        Returns: number of newly advanced session checkpoints.
        """
        print(f'self={object.__repr__(self)}')
        changed = 0
        for path, cursor in self.cursors.items():
            try:
                stat = path.stat()
                bootstrap = (cursor['inode'] != stat.st_ino or stat.st_size < cursor['offset']
                             or (stat.st_size == cursor['offset'] and stat.st_mtime_ns != cursor['mtime']))
                if bootstrap:
                    cursor.update(inode=stat.st_ino, offset=max(0, stat.st_size - 262144), pending=b'')
                if stat.st_size == cursor['offset']:
                    continue
                with path.open('rb') as stream:
                    stream.seek(cursor['offset'])
                    if bootstrap and cursor['offset']:
                        stream.readline()  # ignore the first potentially partial historical line
                    data = cursor['pending'] + stream.read(262144)
                    cursor['offset'] = stream.tell()
                cursor['mtime'] = stat.st_mtime_ns
                lines = data.split(b'\n')
                cursor['pending'] = lines.pop()
                latest = None
                for line in lines:
                    if not any(word in line for word in (b'"task_started"', b'"task_complete"', b'"turn_aborted"')):
                        continue
                    event = parse_native_workflow_event(line.decode('utf-8', errors='replace'))
                    if event is None:
                        continue
                    if event[0] == 'task_started':
                        if bootstrap:
                            latest = event
                        else:
                            changed += restart_registered_workflow(cursor['row'], event[2], self.state_dir)
                    elif latest and latest[1] == event[1]:
                        latest = None
                if latest:
                    changed += restart_registered_workflow(cursor['row'], latest[2], self.state_dir)
            except OSError:
                continue
        print(changed)
        return changed


def _parse_microstep(cells: list[str], seen: set[int]) -> WorkflowMicrostep | None:
    """Decode one valid legacy or feature-cycle row.

    Parameters: cells - decoded Markdown cells; seen - previously accepted step IDs.
    Returns: a measured microstep, or None for a malformed or duplicate row.
    """
    print(f'cells={cells} seen={seen}')
    result = None
    if len(cells) in {5, 7}:
        try:
            step = int(cells[0])
        except ValueError:
            print(None)
            return None
        phase = cells[1]
        action, status, evidence = cells[-3:]
        feature, stage = cells[2:4] if len(cells) == 7 else ('', '')
        valid_cycle = (len(cells) == 5 or
                       (phase == 'Write code' and bool(feature) and feature != '-' and stage in STAGE_LABELS) or
                       (phase != 'Write code' and feature == '-' and stage == '-'))
        if (step > 0 and step not in seen and phase in PHASE_NAMES
                and action and status in STATUSES and valid_cycle):
            seen.add(step)
            result = WorkflowMicrostep(step, phase, action, status, evidence, feature, stage)
    print(result)
    return result


def _parse_workflow_content(content: str) -> WorkflowProgress:
    """Decode phase rows and microsteps without performing file operations.

    Parameters: content - agent-authored Markdown plan.
    Returns: accepted phase rows and measured actions.
    """
    print(f'content={content}')
    section = ''
    tasks: list[WorkflowTask] = []
    microsteps: list[WorkflowMicrostep] = []
    seen: set[int] = set()
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith('## '):
            section = stripped
            continue
        if not stripped.startswith('|'):
            continue
        cells = [c.strip().replace(r'\|', '|') for c in re.split(r'(?<!\\)\|', stripped.strip('|'))]
        if section == '## Tasks' and len(cells) == 4 and cells[0].isdigit():
            task, status = cells[1][:60], cells[2]
            if task and status in STATUSES and len(tasks) < 4:
                tasks.append((task, status))
        elif section == '## Microsteps':
            step = _parse_microstep(cells, seen)
            if step is not None:
                microsteps.append(step)
    result = WorkflowProgress(tuple(tasks), tuple(microsteps))
    print(result)
    return result


def read_workflow_progress(source: str | Path) -> WorkflowProgress:
    """Read one absolute plan safely and delegate its content parsing.

    Parameters: source - absolute project directory or session-plan path.
    Returns: measured progress, or empty progress for unavailable content.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    if not plan.is_absolute():
        result = WorkflowProgress()
        print(result)
        return result
    requested_at_ns = read_workflow_request_time(plan)
    try:
        metadata = plan.stat()
        if requested_at_ns and metadata.st_mtime_ns <= requested_at_ns:
            result = WorkflowProgress(awaiting_update=True)
            print(result)
            return result
        if metadata.st_size > 64_000:
            result = WorkflowProgress(awaiting_update=bool(requested_at_ns))
            print(result)
            return result
        content = plan.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        result = WorkflowProgress(awaiting_update=bool(requested_at_ns))
        print(result)
        return result
    result = _parse_workflow_content(content)
    if requested_at_ns and not result.tasks:
        result = WorkflowProgress(awaiting_update=True)
    print(result)
    return result


def read_workflow_tasks(source: str | Path) -> tuple[WorkflowTask, ...]:
    """Return outer rows for existing callers.

    Parameters: source - absolute project directory or session-plan path.
    Returns: accepted outer phase/status pairs.
    """
    print(f'source={source}')
    result = read_workflow_progress(source).tasks
    print(result)
    return result


def workflow_stage(tasks: tuple[WorkflowTask, ...]) -> str:
    """Select an active phase, the next pending phase, or completed state.

    Parameters: tasks - ordered phase/status pairs.
    Returns: measured outer stage, Complete, or an empty label.
    """
    print(f'tasks={tasks}')
    for task, status in tasks:
        if status == 'in_progress':
            print(task)
            return task
    pending = next((task for task, status in tasks if status == 'pending'), '')
    completed = any(status == 'complete' for _, status in tasks)
    result = pending or ('Complete' if completed else '')
    print(result)
    return result


def read_workflow_stage(source: str | Path) -> str:
    """Return the outer phase for legacy single-line callers.

    Parameters: source - absolute project directory or session-plan path.
    Returns: measured outer stage label.
    """
    print(f'source={source}')
    result = read_workflow_progress(source).stage
    print(result)
    return result
