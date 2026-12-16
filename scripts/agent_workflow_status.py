"""Read measured phases and per-feature cycles from one launch-project plan.

Wrapped sessions store plans in tracker state. A new user turn archives its
previous plan. Readers also support older project-local plans.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html import escape
from pathlib import Path

WorkflowTask = tuple[str, str]
PLAN_SIZE_LIMIT = 64_000
WORKFLOW_CHECKPOINT_INTERVAL_NS = 15 * 60 * 10**9
INVESTIGATE_PHASE = 'Investigate'
AWAITING_WORKFLOW_LABEL = f'{INVESTIGATE_PHASE} · Awaiting plan'
LEGACY_PHASE_NAMES = ('Establish worktree', 'Plan', 'Write code', 'Write documentation')
PHASE_NAMES = (INVESTIGATE_PHASE, 'Plan', 'Establish worktree', 'Write code', 'Write documentation')
STAGE_LABELS = {'3.1': 'Write tests', '3.2': 'Write code', '3.3': 'Commit'}
SKIPPED_STEP_PREVIEW_LIMIT = 3
STATUSES = frozenset({'pending', 'in_progress', 'complete', 'skipped'})
JOURNAL_STOP_MESSAGE_ID = 'd93fb3c9c24d451a97cea615ce59c00b'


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


def workflow_phase_order(tasks: tuple[WorkflowTask, ...]) -> tuple[str, ...]:
    """Choose the display order associated with the saved task format.

    Parameters: tasks - parsed outer workflow rows.
    Returns: the investigation-first order or the archived four-phase order.
    """
    print(f'tasks={tasks}')
    result = PHASE_NAMES if any(phase == INVESTIGATE_PHASE for phase, _ in tasks) else LEGACY_PHASE_NAMES
    print(result)
    return result


def workflow_feature_numbers(cycles: list[WorkflowMicrostep], phases: tuple[str, ...]) -> dict[str, int]:
    """Map distinct feature cycles to their stable displayed major numbers.

    Parameters: cycles - parsed code-cycle rows in plan order; phases - plan's display order.
    Returns: one display number per feature, starting at Write code.
    """
    print(f'cycles={cycles} phases={phases}')
    features = dict.fromkeys(s.feature for s in cycles)
    result = {feature: number for number, feature in enumerate(features, phases.index('Write code') + 1)}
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


def _workflow_action_label(phase: str, cycles: list[WorkflowMicrostep], phases: tuple[str, ...]) -> str:
    """Number setup phases and feature cycles for the current plan format.

    Parameters: phase - active outer phase; cycles - accepted code-cycle rows in plan order;
        phases - plan's display order.
    Returns: current numbered action or the compatible outer phase caption.
    """
    print(f'phase={phase} cycles={cycles} phases={phases}')
    numbers = workflow_feature_numbers(cycles, phases)
    current = workflow_current_code_step(cycles)
    if phase == 'Write code' and current is not None:
        major = numbers[current.feature]
        substep = current.stage.rsplit('.', 1)[1]
        result = f'{major}.{substep} {STAGE_LABELS[current.stage]}'
    elif phase in phases and (cycles or phases == PHASE_NAMES):
        major = phases.index(phase) + 1
        if phase == 'Write documentation':
            major += max(0, len(numbers) - 1)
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
    ended: str = ''
    unreported: tuple[str, ...] = ()
    skip_reason: str = ''
    interaction_mode: str = ''
    interaction_state: str = ''
    task_pending: bool = False
    checkpoint_due: bool = False

    @property
    def skipped_text(self) -> str:
        """Explain explicit skips and missing completion evidence without inventing work.

        Parameters: self - measured plan and observed turn outcome.
        Returns: grouped skips and any missing-evidence notice, or empty text.
        """
        print(f'self={object.__repr__(self)}')
        tasks = dict(self.tasks)
        names = [phase for phase, status in self.tasks if status == 'skipped' and phase not in self.unreported]
        cycles = [s for s in self.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
        numbers = workflow_feature_numbers(cycles, workflow_phase_order(self.tasks)) if cycles else {}
        groups: dict[tuple[str, str], list[WorkflowMicrostep]] = {}
        for step in self.microsteps:
            if step.status == 'skipped' and tasks.get(step.phase) != 'skipped':
                key = (step.stage, '') if step.stage in STAGE_LABELS else ('', step.action)
                groups.setdefault(key, []).append(step)
        hidden = 0
        for index, ((stage, action), steps) in enumerate(groups.items()):
            if index >= SKIPPED_STEP_PREVIEW_LIMIT:
                hidden += len(steps)
                continue
            label = STAGE_LABELS[stage] if stage else action
            if len(steps) > 1:
                label += f' ×{len(steps)}'
            elif stage:
                label = f'{numbers[steps[0].feature]}.{stage[-1]} {label}'
            names.append(label)
        if hidden:
            names.append(f'{hidden} more in plan')
        lines = [f"Skipped: {', '.join(names)}"] if names else []
        if self.unreported:
            lines.append(f"Skipped (not reported): {', '.join(self.unreported)} · {self.skip_reason}")
        result = '\n'.join(lines)
        print(result)
        return result

    @property
    def stage(self) -> str:
        """Return the active outer phase.

        Parameters: self - measured plan progress.
        Returns: active, pending, completed or interrupted phase label.
        """
        print(f'self={object.__repr__(self)}')
        result = self.ended or (INVESTIGATE_PHASE if self.awaiting_update and not self.tasks
                                else workflow_stage(self.tasks))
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
            if status == 'skipped' and phase not in self.unreported:
                continue
            if any(s.phase == phase for s in self.microsteps):
                done, count = self.phase_counts(phase)
            else:
                done, count = int(status == 'complete'), int(status != 'skipped')
            completed += done
            total += count
        result = completed, total
        print(result)
        return result

    @property
    def label(self) -> str:
        """Describe the current numbered action and feature using measured counts.

        Parameters: self - measured plan progress.
        Returns: current code/docs action with counts, legacy phase caption, or completed label.
        """
        print(f'self={object.__repr__(self)}')
        if self.interaction_mode == 'steering':
            task_label = replace(self, interaction_mode='').label
            result = f'Updating plan · {task_label}' if self.tasks and task_label != 'Complete' else 'Updating plan'
            print(result)
            return result
        if self.interaction_mode == 'question' or self.task_pending:
            task = replace(self, interaction_mode='', interaction_state='', task_pending=False)
            prefix = workflow_interaction(self)['label'] if self.interaction_mode == 'question' else 'Task pending'
            result = f'{prefix} · {task.label}' if task.tasks else prefix
            print(result)
            return result
        if self.ended:
            print(self.ended)
            return self.ended
        if self.awaiting_update and not self.tasks:
            result = AWAITING_WORKFLOW_LABEL
            print(result)
            return result
        phase = self.stage
        completed, total = self.phase_counts(phase)
        cycles = [s for s in self.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
        phases = workflow_phase_order(self.tasks)
        label = _workflow_action_label(phase, cycles, phases)
        docs = [s for s in self.microsteps if s.phase == 'Write documentation']
        if phase == 'Write documentation' and len(docs) > 1:
            current = workflow_current_code_step(docs)
            if current is not None:
                label += f' · {current.action}'
        separator = ' · ' if cycles or phases == PHASE_NAMES else ' '
        result = f'{label}{separator}{completed} out of {total}' if total else label
        if self.checkpoint_due:
            result += ' · Plan update overdue'
        print(result)
        return result


def session_workflow_path(session_id: str, project: Path, state_dir: Path | None = None) -> Path:
    """Build a private workflow path outside the launch project.

    Parameters: session_id - registry identity; project - launch directory;
        state_dir - optional tracker state override.
    Returns: absolute Markdown path for the registered session.
    """
    print(f'session_id={session_id} project={project} state_dir={state_dir}', file=sys.stderr)
    default = Path.home() / '.local/state/codex-agent-tracker'
    state = state_dir or Path(os.environ.get('CODEX_AGENT_TRACKER_STATE_DIR') or default)
    directory = (state / 'workflow').resolve()
    if directory.is_relative_to(project.resolve()):
        directory = (default / 'workflow').resolve()
    if directory.is_relative_to(project.resolve()):
        raise ValueError('workflow state must be outside the launch project')
    result = directory / f'{session_id}.md'
    print(result, file=sys.stderr)
    return result


def assigned_workflow_path(row: dict, state_dir: Path | None = None) -> Path | None:
    """Validate an assigned workflow path against its registry session.

    Parameters: row - registry metadata; state_dir - optional tracker state override.
    Returns: the assigned plan, including legacy sessions, or None.
    """
    print(f'row={object.__repr__(row)} state_dir={state_dir}', file=sys.stderr)
    project = Path(str(row.get('project_path') or ''))
    env = row.get('launch_env') or {}
    session_id = str(row.get('id') or '')
    candidate = Path(str(env.get('ACC_WORKFLOW_FILE') or '')) if isinstance(env, dict) else Path()
    result = None
    if project.is_absolute() and session_id and candidate.is_absolute() and candidate.name == f'{session_id}.md':
        legacy = project / 'tmp' / 'workflow' / candidate.name
        if candidate == legacy or candidate == session_workflow_path(session_id, project, state_dir):
            result = candidate
    print(result, file=sys.stderr)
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
    for path in (plan, plan.with_suffix('.request.json'), plan.with_suffix('.completion.json')):
        try:
            metadata = path.stat()
            identities.append((metadata.st_ino, metadata.st_mtime_ns, metadata.st_size))
        except OSError:
            identities.append(None)
    result = tuple(identities)
    print(result)
    return result


def read_workflow_request(source: str | Path) -> dict:
    """Read bounded turn and plan freshness checkpoints for one session.

    Parameters: source - absolute project or private workflow file.
    Returns: validated checkpoint fields, or an empty mapping without valid metadata.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    result = {}
    try:
        checkpoint = plan.with_suffix('.request.json')
        if checkpoint.stat().st_size <= 4096:
            document = json.loads(checkpoint.read_text(encoding='utf-8'))
            value = document.get('requested_at_ns') if isinstance(document, dict) else None
            if type(value) is int and value > 0:
                plan_value = document.get('plan_requested_at_ns', value)
                if type(plan_value) is int and 0 <= plan_value <= value:
                    result = {'requested_at_ns': value, 'plan_requested_at_ns': plan_value}
                    mode = document.get('mode', '')
                    if mode in {'task', 'continue', 'question'}:
                        result['mode'] = mode
                    turn = document.get('turn_id')
                    if isinstance(turn, str):
                        result['turn_id'] = turn
                    retained = document.get('retained_plan_requested_at_ns', plan_value)
                    if type(retained) is int and 0 <= retained <= value:
                        result['retained_plan_requested_at_ns'] = retained
                    if document.get('steering') is True:
                        result['steering'] = True
                    receipt = document.get('steering_receipt_ns')
                    if type(receipt) is int and receipt > 0:
                        result['steering_receipt_ns'] = receipt
                    if document.get('awaiting_input') is True:
                        result['awaiting_input'] = True
                    recovery = document.get('boot_continuation_ns')
                    if type(recovery) is int and recovery > value:
                        result['boot_continuation_ns'] = recovery
    except (OSError, UnicodeError, ValueError):
        pass
    print(result)
    return result


def read_workflow_request_time(source: str | Path) -> int:
    """Read the current turn's epoch for completion and publication guards.

    Parameters: source - absolute project or private workflow file.
    Returns: latest turn epoch in nanoseconds, or zero without valid metadata.
    """
    print(f'source={source}')
    result = read_workflow_request(source).get('requested_at_ns', 0)
    print(result)
    return result


def open_workflow_plan(plan: Path, requested_at_ns: int, last_receipt_ns: int = 0) -> None:
    """Reserve an empty plan for a user turn and preserve the previous file.

    Parameters: plan - stable Markdown path; requested_at_ns - turn boundary
        in nanoseconds, used to identify its archive and recognize early writes;
        last_receipt_ns - prior ACC append to the old plan, if any.
    Returns: None.
    """
    print(f'plan={plan} requested_at_ns={requested_at_ns} last_receipt_ns={last_receipt_ns}')
    try:
        previous = plan.stat()
    except FileNotFoundError:
        previous = None
    if previous is not None and (previous.st_mtime_ns < requested_at_ns or previous.st_mtime_ns == last_receipt_ns):
        archive = plan.with_name(f'{plan.stem}.{requested_at_ns}.previous.md')
        plan.rename(archive)
    try:
        os.close(os.open(plan, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        # A fast agent may have already written its plan for this turn.
        pass
    print(None)


def append_workflow_followup(plan: Path, prompt: str, requested_at_ns: int, last_receipt_ns: int) -> int:
    """Record a steering prompt in the existing file without changing measured rows.

    Parameters: plan - assigned Markdown file; prompt - accepted user input;
        requested_at_ns - event time; last_receipt_ns - previous ACC append time.
    Returns: last ACC append timestamp, or zero when there is no applicable receipt.
    """
    print(f'plan={plan} prompt={prompt} requested_at_ns={requested_at_ns} last_receipt_ns={last_receipt_ns}')
    text = ' '.join(prompt.split())
    excerpt = text[:1000] + ('…' if len(text) > 1000 else '')
    result = 0
    if excerpt:
        entry = f'\n\n> Follow-up received: {escape(excerpt, quote=False)}\n'.encode('utf-8')
        try:
            with os.fdopen(os.open(plan, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW), 'rb+') as stream:
                observed = os.fstat(stream.fileno())
                already_updated = observed.st_mtime_ns > requested_at_ns and observed.st_mtime_ns != last_receipt_ns
                if not already_updated and 0 < observed.st_size <= PLAN_SIZE_LIMIT - len(entry):
                    stream.seek(max(0, observed.st_size - len(entry)))
                    if stream.read(len(entry)) != entry:
                        stream.write(entry)
                        stream.flush()
                    result = os.fstat(stream.fileno()).st_mtime_ns
        except OSError:
            pass
    print(result)
    return result


def record_workflow_request(source: str | Path, submitted_at: float, continuation: bool = False,
                            mode: str = '', turn_id: str = '', recovered_plan_ns: int | None = None, *,
                            new_plan: bool = False, steering: bool = False, prompt: str = '',
                            retain_plan: bool = False) -> bool:
    """Record turn time and reserve a new plan for a new user turn.

    Parameters: source - private workflow path; submitted_at - actual submission epoch;
        continuation - whether this turn continues the existing user objective;
        mode - parsed task, continue or question activity; turn_id - native identity for reclassification;
        recovered_plan_ns - historical task boundary for a legacy checkpoint recovered from its rollout;
        new_plan - whether a live user-turn start owns a new Markdown file;
        steering - whether a user prompt applies to a turn already in progress;
        prompt - real user input to record in an existing plan during steering;
        retain_plan - launcher flag for a promptless lifecycle turn that must keep the saved plan.
    Returns: True when a newer checkpoint was written, otherwise False.
    """
    print(f'source={source} submitted_at={submitted_at} continuation={continuation} mode={mode} turn_id={turn_id} recovered_plan_ns={recovered_plan_ns} new_plan={new_plan} steering={steering} prompt={prompt} retain_plan={retain_plan}')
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
            previous = read_workflow_request(plan)
            current_mode = mode or ('continue' if continuation else 'task')
            if steering and not turn_id:
                turn_id = previous.get('turn_id', '')
            same_turn = bool(turn_id and turn_id == previous.get('turn_id'))
            recovering = not same_turn and 0 < previous.get('boot_continuation_ns', 0) <= requested_at_ns
            if recovering:
                current_mode = 'continue'
                new_plan = False
                steering = False
            migration = 'mode' not in previous and recovered_plan_ns is not None
            if same_turn and read_workflow_completion(plan).get('requested_at_ns') == previous['requested_at_ns']:
                print(False)
                return False
            if (requested_at_ns < previous.get('requested_at_ns', 0)
                    or (requested_at_ns == previous.get('requested_at_ns', 0)
                        and not migration and (not same_turn or (current_mode == previous.get('mode')
                            and steering == previous.get('steering', False))))):
                print(False)
                return False
            retained = previous.get('retained_plan_requested_at_ns', 0) if same_turn else previous.get('plan_requested_at_ns', 0)
            if migration:
                retained = recovered_plan_ns
            plan_requested = retained if current_mode in {'continue', 'question'} else requested_at_ns
            # A promptless lifecycle hook flagged by the launcher (automatic
            # turn, not a new user request) continues the retained plan instead
            # of archiving it, so a working session never drops back to
            # "awaiting plan".
            promptless_continuation = retain_plan and not prompt and bool(previous)
            if new_plan and not same_turn and not promptless_continuation:
                open_workflow_plan(plan, requested_at_ns, previous.get('steering_receipt_ns', 0))
                plan_requested = requested_at_ns
            elif steering or same_turn or promptless_continuation:
                plan_requested = recovered_plan_ns if migration else previous.get('plan_requested_at_ns', 0)
            receipt = 0
            if steering:
                receipt = append_workflow_followup(plan, prompt, requested_at_ns,
                    previous.get('steering_receipt_ns', 0))
            request = {'requested_at_ns': requested_at_ns,
                'plan_requested_at_ns': plan_requested, 'mode': current_mode,
                'turn_id': turn_id, 'retained_plan_requested_at_ns': retained,
                'steering': steering, 'steering_receipt_ns': receipt}
            if (same_turn or steering) and previous.get('awaiting_input'):
                request['awaiting_input'] = True
            if not recovering and previous.get('boot_continuation_ns', 0) > requested_at_ns:
                request['boot_continuation_ns'] = previous['boot_continuation_ns']
            temporary.write_text(json.dumps(request) + '\n', encoding='utf-8')
            temporary.replace(checkpoint)
    except OSError:
        print(False)
        return False
    print(True)
    return True


def update_workflow_recovery(
    plan: Path, *, turn_id: str = "", awaiting_input: bool | None = None,
    boot_continuation_ns: int = 0,
) -> None:
    """Record a recovery launch or a native input wait beside the owning turn.

    Parameters: plan - exact registered plan; turn_id - native input turn id;
        awaiting_input - whether this turn still has outstanding input requests;
        boot_continuation_ns - launch time of the resumed process.
    Returns: None after updating the checkpoint or ignoring an obsolete turn.
    """
    print(f"plan={plan} turn_id={turn_id} awaiting_input={awaiting_input} "
          f"boot_continuation_ns={boot_continuation_ns}", file=sys.stderr)
    if plan.is_absolute():
        checkpoint = plan.with_suffix('.request.json')
        try:
            with plan.with_suffix('.request.lock').open('a') as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                request = read_workflow_request(plan)
                if request:
                    if awaiting_input is not None and turn_id and turn_id == request.get('turn_id'):
                        request['awaiting_input'] = awaiting_input
                    elif boot_continuation_ns > request['requested_at_ns']:
                        request['boot_continuation_ns'] = boot_continuation_ns
                    else:
                        print(None, file=sys.stderr)
                        return
                    temporary = checkpoint.with_suffix('.json.tmp')
                    temporary.write_text(json.dumps(request) + '\n', encoding='utf-8')
                    temporary.replace(checkpoint)
        except OSError:
            pass
    print(None, file=sys.stderr)


def read_workflow_completion(source: str | Path) -> dict:
    """Read a bounded backend-only turn-end checkpoint.

    Parameters: source - assigned plan or launch directory.
    Returns: validated end time, owning request and outcome, or an empty mapping.
    """
    print(f'source={source}')
    result = {}
    try:
        path = _plan_path(source).with_suffix('.completion.json')
        if path.stat().st_size <= 4096:
            document = json.loads(path.read_text(encoding='utf-8'))
            if (isinstance(document, dict)
                    and type(document.get('requested_at_ns')) is int
                    and type(document.get('completed_at_ns')) is int
                    and 0 < document['requested_at_ns'] <= document['completed_at_ns']
                    and document.get('outcome') in {'Complete', 'Interrupted'}):
                result = document
    except (OSError, UnicodeError, ValueError):
        pass
    print(result)
    return result


def _write_workflow_completion(plan: Path, completion: dict) -> None:
    """Replace a completion checkpoint atomically while the request lock is held.

    Parameters: plan - assigned Markdown path; completion - validated turn-end fields.
    Returns: None.
    """
    print(f'plan={plan} completion={completion}')
    checkpoint = plan.with_suffix('.completion.json')
    temporary = checkpoint.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(completion) + '\n', encoding='utf-8')
    temporary.replace(checkpoint)
    print(None)


def record_workflow_completion(
    source: str | Path, completed_at: float, outcome: str, *, shutdown_interrupted: bool = False,
) -> bool:
    """Record an observed end under the same UI lock used for prompt starts.

    Parameters: source - absolute assigned plan; completed_at - actual end epoch;
        outcome - Complete or Interrupted; shutdown_interrupted - OS shutdown
        was observed at this specific completion time.
    Returns: whether a new end checkpoint was written for the current request.
    """
    print(f'source={source} completed_at={completed_at} outcome={outcome} shutdown_interrupted={shutdown_interrupted}')
    plan = _plan_path(source)
    if not plan.is_absolute() or outcome not in {'Complete', 'Interrupted'}:
        print(False)
        return False
    ended_ns = int(completed_at * 1_000_000_000)
    try:
        with plan.with_suffix('.request.lock').open('a') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            requested = read_workflow_request_time(plan)
            previous = read_workflow_completion(plan)
            if not requested or ended_ns < requested:
                print(False)
                return False
            same_request = previous.get('requested_at_ns') == requested
            prior_end = previous.get('completed_at_ns', 0) if same_request else 0
            new_shutdown_evidence = (
                shutdown_interrupted and outcome == 'Interrupted'
                and previous.get('outcome') == 'Interrupted'
                and previous.get('shutdown_interrupted') is not True
            )
            if prior_end > ended_ns or (prior_end == ended_ns and not new_shutdown_evidence):
                print(False)
                return False
            completion = {'requested_at_ns': requested, 'completed_at_ns': ended_ns, 'outcome': outcome}
            if outcome == 'Interrupted' and shutdown_interrupted:
                completion['shutdown_interrupted'] = True
            _write_workflow_completion(plan, completion)
    except OSError:
        print(False)
        return False
    print(True)
    return True


def system_shutdown_in_progress() -> bool:
    """Read system shutdown state without requesting any system action.

    Parameters: none.
    Returns: whether logind or the system manager confirms shutdown.
    """
    print("parameters=none", file=sys.stderr)
    queries = (
        (["busctl", "--system", "get-property", "org.freedesktop.login1",
          "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PreparingForShutdown"], "b true"),
        (["systemctl", "--system", "is-system-running"], "stopping"),
    )
    for command, expected in queries:
        try:
            response = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, timeout=1, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if response.stdout.strip() == expected:
            print(True, file=sys.stderr)
            return True
    print(False, file=sys.stderr)
    return False


def _shutdown_journal_bounds(output: str) -> tuple[int, int]:
    """Find the most recent shutdown interval in ordered journal records.

    Parameters: output - JSON lines selected for shutdown start, target and journal stop.
    Returns: logind start and latest confirmed shutdown time in nanoseconds.
    """
    print(f'output={output}', file=sys.stderr)
    shutdown_boot = None
    started_ns = ended_ns = 0
    for line in output.splitlines():
        record = json.loads(line)
        record_boot = record.get('_BOOT_ID')
        if not record_boot:
            continue
        at_ns = int(record['__REALTIME_TIMESTAMP']) * 1000
        if record.get('SHUTDOWN'):
            shutdown_boot = record_boot
            started_ns, ended_ns = at_ns, 0
        elif record_boot == shutdown_boot:
            if record.get('UNIT') == 'shutdown.target' and at_ns >= started_ns:
                ended_ns = at_ns
            elif ended_ns and record.get('MESSAGE_ID') == JOURNAL_STOP_MESSAGE_ID:
                ended_ns = max(ended_ns, at_ns)
    result = (started_ns, ended_ns)
    print(result, file=sys.stderr)
    return result


def previous_shutdown_interrupted(completed_ns: int, boot_ns: int) -> bool:
    """Check whether an interrupted turn ended during the prior system shutdown.

    Parameters: completed_ns - interruption epoch in nanoseconds; boot_ns - current boot epoch.
    Returns: whether the interruption falls between shutdown start and the last confirmed shutdown event.
    """
    print(f"completed_ns={completed_ns} boot_ns={boot_ns}", file=sys.stderr)
    result = False
    try:
        response = subprocess.run(
            ["journalctl", "--system", "--boot=-1", "--quiet", "--no-pager", "--output=json",
             "--output-fields=SHUTDOWN,UNIT,MESSAGE_ID", "--lines=8", "_SYSTEMD_UNIT=systemd-logind.service",
             "_UID=0", "SHUTDOWN=reboot", "SHUTDOWN=poweroff", "SHUTDOWN=halt", "SHUTDOWN=kexec",
             "+", "_PID=1", "UNIT=shutdown.target", "JOB_TYPE=start", "JOB_RESULT=done",
             "+", "_UID=0", "_SYSTEMD_UNIT=systemd-journald.service", f"MESSAGE_ID={JOURNAL_STOP_MESSAGE_ID}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=1, check=False,
        )
        if response.returncode == 0:
            started_ns, ended_ns = _shutdown_journal_bounds(response.stdout)
            result = 0 < started_ns <= completed_ns <= ended_ns < boot_ns
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.TimeoutExpired):
        pass
    print(result, file=sys.stderr)
    return result


def workflow_ended_during_shutdown(completion: dict, requested_ns: int, boot_ns: int) -> bool:
    """Check shutdown evidence for the current workflow request's saved interruption.

    Parameters: completion - saved end checkpoint; requested_ns - owning request epoch;
        boot_ns - current boot epoch, with all times in nanoseconds.
    Returns: whether the matching request ended during shutdown before this boot.
    """
    print(f"completion={completion} requested_ns={requested_ns} boot_ns={boot_ns}", file=sys.stderr)
    ended_ns = completion.get("completed_at_ns", 0)
    result = (
        completion.get("requested_at_ns") == requested_ns
        and completion.get("outcome") == "Interrupted"
        and 0 < requested_ns <= ended_ns < boot_ns
        and (completion.get("shutdown_interrupted") is True
             or previous_shutdown_interrupted(ended_ns, boot_ns))
    )
    print(result, file=sys.stderr)
    return result


def reopen_vibe_workflow(
    row: dict, requested_ns: int, turn_id: str, completion: dict, state_dir: Path,
) -> bool:
    """Remove the superseded shutdown checkpoint for a verified native Vibe replay.

    Parameters: row - registered Vibe session; requested_ns - saved request epoch;
        turn_id - replayed native turn; completion - previously confirmed shutdown end;
        state_dir - directory for the workflow display update.
    Returns: whether the replay still owns the request and its older end was cleared.
    """
    print(f"row={object.__repr__(row)} requested_ns={requested_ns} turn_id={turn_id} "
          f"completion={completion} state_dir={state_dir}", file=sys.stderr)
    plan = workflow_request_source(row)
    result = False
    if row.get("kind") == "vibe" and plan is not None and completion.get("outcome") == "Interrupted":
        try:
            with plan.with_suffix(".request.lock").open("a") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                request = read_workflow_request(plan)
                if (requested_ns == request.get("requested_at_ns") == completion.get("requested_at_ns")
                        and turn_id == request.get("turn_id")
                        and completion == read_workflow_completion(plan)):
                    plan.with_suffix(".completion.json").unlink()
                    result = True
        except OSError:
            pass
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            pass
    print(result, file=sys.stderr)
    return result


def finish_registered_workflow(
    row: dict, completed_at: float, state_dir: Path, outcome: str = 'Complete', *, live_end: bool = False,
) -> bool:
    """End only the assigned session's UI workflow without altering its plan.

    Parameters: row - registered session; completed_at - native or hook end epoch;
        state_dir - display payload directory; outcome - Complete or Interrupted;
        live_end - whether the end came from a live hook or watcher.
    Returns: whether this session's end checkpoint advanced.
    """
    print(f'row={object.__repr__(row)} completed_at={completed_at} state_dir={state_dir} outcome={outcome} live_end={live_end}')
    source = workflow_request_source(row)
    shutdown_interrupted = (
        source is not None and live_end and outcome == 'Interrupted'
        and row.get('kind') not in {None, 'codex'}
        and 0 <= time.time() - completed_at <= 10
        and system_shutdown_in_progress()
    )
    result = source is not None and record_workflow_completion(
        source, completed_at, outcome, shutdown_interrupted=shutdown_interrupted,
    )
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            pass
    print(result)
    return result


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


def restart_registered_workflow(row: dict, submitted_at: float, state_dir: Path,
                                continuation: bool = False, mode: str = '', turn_id: str = '',
                                recovered_plan_ns: int | None = None, *, new_plan: bool = False,
                                steering: bool = False, prompt: str = '', retain_plan: bool = False) -> bool:
    """Advance a UI checkpoint and directly refresh the owning taskbar row.

    Parameters: row - registered session; submitted_at - actual start epoch;
        state_dir - display payload directory; continuation - preserve the existing goal's plan;
        mode - parsed activity; turn_id - native turn identity;
        recovered_plan_ns - actual historical task boundary for legacy recovery;
        new_plan - whether the accepted user turn owns a fresh plan file;
        steering - whether a user prompt applies to a turn already in progress;
        prompt - accepted user text to record for active work;
        retain_plan - launcher flag for a promptless lifecycle turn that must keep the saved plan.
    Returns: whether the session's checkpoint advanced.
    """
    print(f'row={object.__repr__(row)} submitted_at={submitted_at} state_dir={state_dir} continuation={continuation} mode={mode} turn_id={turn_id} recovered_plan_ns={recovered_plan_ns} new_plan={new_plan} steering={steering} prompt={prompt} retain_plan={retain_plan}')
    source = workflow_request_source(row)
    result = source is not None and record_workflow_request(
        source, submitted_at, continuation, mode, turn_id, recovered_plan_ns,
        new_plan=new_plan, steering=steering, prompt=prompt, retain_plan=retain_plan)
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            # A display write cannot affect a native turn or its prompt hook.
            pass
    print(result)
    return result


def workflow_prompt_mode(prompt: str) -> str:
    """Classify explicit resume and conversational requests without model calls.

    Parameters: prompt - submitted user text.
    Returns: continue, question, or task for unclassified implementation requests.
    """
    print(f'prompt={prompt}')
    text = prompt.strip().lower()
    if re.match(r'^/?(?:cont(?:inue)?|resume)(?:[.!\s]|$)', text):
        result = 'continue'
    elif (not re.search(r'(?:^|[.!?,;]\s+|\band\s+)(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:fix|implement|add|change|update|create|remove|build|make changes)\b', text)
          and (text.endswith('?') or re.match(r'^(?:what|why|how|where|when|which|explain|status\b)', text))):
        result = 'question'
    else:
        result = 'task'
    print(result)
    return result


def workflow_interaction(progress: WorkflowProgress) -> dict:
    """Describe conversational activity independently of measured task work.

    Parameters: progress - parsed plan and observed turn state.
    Returns: activity mode, state and display label, or an empty mapping.
    """
    print(f'progress={progress}')
    result = {}
    if progress.interaction_mode:
        mode, state = progress.interaction_mode, progress.interaction_state
        label = {
            'question': 'Question answered' if state == 'complete' else 'Question',
            'continue': 'Continuing', 'steering': 'Updating plan', 'task': 'Task',
        }.get(mode, 'Task')
        result = {'mode': mode, 'state': state, 'label': label}
    print(result)
    return result


def parse_native_workflow_prompt(item: dict, started_turn: str = '') -> tuple[str, float, str] | None:
    """Read user messages that can change the workflow activity.

    Parameters: item - decoded native rollout record; started_turn - observed native turn id.
    Returns: activity, UTC epoch and text for genuine user input, or None for other records.
    """
    print(f'item={item} started_turn={started_turn}')
    result = None
    payload = item.get('payload') or {}
    if not isinstance(payload, dict):
        print(None)
        return None
    text = ''
    has_image = False
    turn_id = payload.get('turn_id')
    if item.get('type') == 'event_msg' and payload.get('type') == 'user_message':
        text = payload.get('message', '')
        has_image = bool(payload.get('images') or payload.get('local_images'))
    elif item.get('type') == 'response_item' and payload.get('type') == 'message' and payload.get('role') == 'user':
        content = payload.get('content')
        content = [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []
        text = ' '.join(c['text'] for c in content if isinstance(c.get('text'), str))
        has_image = any(c.get('type') == 'input_image' for c in content)
        metadata = payload.get('internal_chat_message_metadata_passthrough')
        if isinstance(metadata, dict):
            turn_id = metadata.get('turn_id')
            items = metadata.get('content_item_metadata')
            if isinstance(items, list) and items and not any(
                isinstance(c, dict) and isinstance(c.get('provenance'), dict)
                and c['provenance'].get('type') == 'user' for c in items
            ):
                print(None)
                return None
    if (isinstance(text, str) and (text.strip() or has_image)
            and (not started_turn or not turn_id or turn_id == started_turn)
            and not text.lstrip().startswith(('# AGENTS.md', '<environment_context>', '<codex_internal_context'))):
        try:
            stamp = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
            mode = workflow_prompt_mode(text)
            if stamp.tzinfo:
                result = mode, stamp.timestamp(), text.strip() or '[Image attachment]'
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
    print(result)
    return result


def native_workflow_continuation(payload: dict) -> bool:
    """Classify explicit native goal attribution without guessing from prompt text.

    Parameters: payload - decoded native lifecycle payload.
    Returns: True only for a goal-triggered task start.
    """
    print(f'payload={payload}')
    attribution = payload.get('turn_attribution')
    result = (payload.get('type') == 'task_started' and isinstance(attribution, dict)
              and attribution.get('turn_trigger') == 'goal')
    print(result)
    return result


def parse_native_goal_creation(item: dict) -> tuple[float, str] | None:
    """Read a newly created active goal before its first native turn starts.

    Parameters: item - decoded native rollout record.
    Returns: creation event time and goal text, or None for other records.
    """
    print(f'item={item}')
    result = None
    payload = item.get('payload')
    if (item.get('type') == 'event_msg' and isinstance(payload, dict)
            and payload.get('type') == 'thread_goal_updated'):
        goal = payload.get('goal')
        if (isinstance(goal, dict) and goal.get('status') == 'active'
                and isinstance(goal.get('objective'), str) and goal['objective'].strip()
                and goal.get('tokensUsed') == 0 and goal.get('timeUsedSeconds') == 0
                and type(goal.get('createdAt')) is int and goal['createdAt'] == goal.get('updatedAt')):
            try:
                stamp = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
                if stamp.tzinfo and int(stamp.timestamp()) == goal['createdAt']:
                    result = stamp.timestamp(), goal['objective']
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                pass
    print(result)
    return result


def parse_native_workflow_event(item: dict) -> tuple[str, str, float, bool] | None:
    """Convert a native lifecycle record into a validated UI event.

    Parameters: item - decoded native rollout record.
    Returns: event selector, turn id, epoch and continuation flag, or None for unrelated/bad records.
    """
    print(f'item={item}')
    result = None
    try:
        payload = item.get('payload')
        if (item.get('type') == 'event_msg' and isinstance(payload, dict)
                and payload.get('type') in {'task_started', 'task_complete', 'turn_aborted'}
                and isinstance(payload.get('turn_id'), str) and payload['turn_id']):
            instant = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
            if instant.tzinfo is not None:
                result = (payload['type'], payload['turn_id'], instant.astimezone(timezone.utc).timestamp(),
                          native_workflow_continuation(payload))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        pass
    print(result)
    return result


class NativeWorkflowStarts:
    """Observe native turn boundaries for UI purposes without touching lifecycle state."""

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
        """Discover exact runtime rollouts and their current native turn identities.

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
                    context = state.get('session_context', {}).get(str(path), {})
                    active = bool(context.get('turn_id') and context['turn_id'] != context.get('last_completed_turn_id'))
                    start = None
                    if active:
                        start = parse_native_workflow_event({'type': 'event_msg',
                            'timestamp': context.get('task_started_at'), 'payload': {
                            'type': 'task_started', 'turn_id': context['turn_id'],
                            'turn_attribution': {'turn_trigger': 'goal' if context.get('workflow_continuation') else 'user'}}})
                    self.cursors[path] = {'identity': (row['id'], str(home), native),
                        'row': row, 'inode': None, 'offset': 0, 'pending': b'', 'mtime': 0,
                        'turn': context.get('turn_id', ''), 'active': active, 'start': start}
                self.cursors[path]['row'] = row
        self.cursors = {p: c for p, c in self.cursors.items() if p in retained}
        print(None)

    def poll(self) -> int:
        """Consume native starts and matching ends without waiting for status scans.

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
                # A saved start can be outside the bounded rollout tail. Inspect
                # the tail for a matching end before opening any Markdown file.
                latest = cursor.pop('start', None) if bootstrap else None
                latest_prompt = None
                for line in lines:
                    if not any(word in line for word in (b'"task_started"', b'"task_complete"', b'"turn_aborted"',
                            b'"thread_goal_updated"', b'"user_message"', b'"role": "user"', b'"role":"user"')):
                        continue
                    try:
                        item = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(item, dict):
                        continue
                    goal = parse_native_goal_creation(item)
                    if goal is not None:
                        goal_at, objective = goal
                        if cursor['active'] and (not latest or goal_at > latest[2]):
                            if bootstrap:
                                latest_prompt = ('task', goal_at, objective)
                            else:
                                changed += restart_registered_workflow(cursor['row'], goal_at, self.state_dir,
                                    turn_id=cursor['turn'], steering=True, prompt=objective)
                        else:
                            cursor['new_goal'] = True
                        continue
                    prompt = parse_native_workflow_prompt(item, cursor['turn'])
                    if prompt:
                        if bootstrap:
                            latest_prompt = prompt if latest else None
                        elif cursor['active']:
                            changed += restart_registered_workflow(cursor['row'], prompt[1], self.state_dir,
                                mode=prompt[0], turn_id=cursor['turn'], steering=True, prompt=prompt[2])
                        continue
                    event = parse_native_workflow_event(item)
                    if event is None:
                        continue
                    if event[0] == 'task_started':
                        if cursor.pop('new_goal', False):
                            event = (*event[:3], False)
                        cursor['turn'] = event[1]
                        cursor['active'] = True
                        if bootstrap:
                            latest = event
                            latest_prompt = None
                        else:
                            changed += restart_registered_workflow(cursor['row'], event[2], self.state_dir,
                                event[3], turn_id=event[1], new_plan=not event[3])
                    elif cursor['turn'] == event[1]:
                        cursor['active'] = False
                        finish_registered_workflow(cursor['row'], event[2], self.state_dir,
                            'Interrupted' if event[0] == 'turn_aborted' else 'Complete', live_end=not bootstrap)
                        if latest and latest[1] == event[1]:
                            latest = None
                if latest:
                    changed += restart_registered_workflow(cursor['row'], latest[2], self.state_dir,
                        latest[3], turn_id=latest[1], new_plan=not latest[3])
                    if latest_prompt:
                        changed += restart_registered_workflow(cursor['row'], latest_prompt[1], self.state_dir,
                            mode=latest_prompt[0], turn_id=latest[1], steering=True, prompt=latest_prompt[2])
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
            if task and status in STATUSES and len(tasks) < len(PHASE_NAMES):
                tasks.append((task, status))
        elif section == '## Microsteps':
            step = _parse_microstep(cells, seen)
            if step is not None:
                microsteps.append(step)
    result = WorkflowProgress(tuple(tasks), tuple(microsteps))
    print(result)
    return result


def effective_phase_tasks(tasks: tuple[WorkflowTask, ...],
                          microsteps: tuple[WorkflowMicrostep, ...]) -> tuple[WorkflowTask, ...]:
    """Reconcile stale outer phase rows with their measured microstep evidence.

    Agents sometimes update only the Microsteps table, leaving an outer Tasks
    row at ``in_progress``/``pending`` while every microstep of that or a later
    phase is already complete; the indicator would then pin the session at the
    planning phase even though the work finished. This never downgrades an
    explicitly completed or skipped row: a phase is complete when its row says
    so or all its non-skipped microsteps are complete, in progress when either
    its row or one of its microsteps is, and a step-less row counts as complete
    once a later phase has begun (in-progress or complete microsteps).

    Parameters: tasks - accepted outer phase/status pairs in plan order;
        microsteps - accepted microstep rows in plan order.
    Returns: the same phases with statuses reconciled against microstep evidence.
    """
    print(f'tasks={tasks} microsteps={microsteps}')
    order = {name: index for index, name in enumerate(workflow_phase_order(tasks))}
    later_started = False
    result: list[WorkflowTask] = []
    for index in range(len(tasks) - 1, -1, -1):
        name, status = tasks[index]
        steps = [s for s in microsteps if s.phase == name and s.status != 'skipped']
        effective = status
        if status in {'pending', 'in_progress'}:
            if steps:
                if all(s.status == 'complete' for s in steps):
                    effective = 'complete'
                elif status == 'in_progress' or any(s.status == 'in_progress' for s in steps):
                    effective = 'in_progress'
                else:
                    effective = 'pending'
            elif later_started:
                effective = 'complete'
        later_started = later_started or any(
            s.status in {'in_progress', 'complete'} and order.get(s.phase, -1) > order.get(name, -1)
            for s in microsteps if s.status != 'skipped')
        result.append((name, effective))
    result.reverse()
    result_tuple = tuple(result)
    print(result_tuple)
    return result_tuple


def read_workflow_progress(source: str | Path) -> WorkflowProgress:
    """Read one absolute plan safely and delegate its content parsing.

    Parameters: source - absolute project directory or session-plan path.
    Returns: measured progress or observed turn outcome, with unavailable reports identified.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    if not plan.is_absolute():
        result = WorkflowProgress()
        print(result)
        return result
    request = read_workflow_request(plan)
    requested_at_ns = request.get('requested_at_ns', 0)
    plan_requested_at_ns = request.get('plan_requested_at_ns', 0)
    progress = _read_current_workflow_plan(plan, plan_requested_at_ns)
    if progress.tasks:
        progress = replace(progress, tasks=effective_phase_tasks(progress.tasks, progress.microsteps))
    completion = read_workflow_completion(plan)
    result = _completed_workflow_progress(progress, requested_at_ns, completion)
    mode = request.get('mode', '')
    ended = completion.get('requested_at_ns') == requested_at_ns and bool(requested_at_ns)
    if mode == 'question' and progress.awaiting_update and not ended:
        result = progress
    elif mode == 'question':
        result = replace(progress, interaction_mode=mode, interaction_state='complete' if ended else 'active')
    elif progress.tasks and any(status in {'pending', 'in_progress'} for _, status in progress.tasks):
        interaction_state = 'complete' if ended else 'active'
        result = replace(
            progress, interaction_mode=mode, interaction_state=interaction_state, task_pending=ended,
            checkpoint_due=not ended and workflow_checkpoint_due(plan, requested_at_ns, time.time_ns()),
        )
    elif mode:
        result = replace(result, interaction_mode=mode, interaction_state='complete' if ended else 'active')
    if request.get('steering') and progress.tasks and not ended:
        try:
            if plan.stat().st_mtime_ns <= max(requested_at_ns, request.get('steering_receipt_ns', 0)):
                result = replace(result, interaction_mode='steering', interaction_state='active')
        except OSError:
            pass
    print(result)
    return result


def workflow_checkpoint_due(plan: Path, requested_at_ns: int, now_ns: int) -> bool:
    """Check whether the active plan has missed its periodic reporting checkpoint.

    Parameters: plan - absolute path of the current unfinished plan;
        requested_at_ns - start time of its current request in nanoseconds; now_ns - current time in nanoseconds.
    Returns: whether both the request and its latest plan update are at least 15 minutes old.
    """
    print(f'plan={plan} requested_at_ns={requested_at_ns} now_ns={now_ns}')
    result = False
    if requested_at_ns and now_ns - requested_at_ns >= WORKFLOW_CHECKPOINT_INTERVAL_NS:
        try:
            result = now_ns - plan.stat().st_mtime_ns >= WORKFLOW_CHECKPOINT_INTERVAL_NS
        except OSError:
            pass
    print(result)
    return result


def _completed_workflow_progress(progress: WorkflowProgress, requested: int, completion: dict) -> WorkflowProgress:
    """Project missing reports as skipped once the owning turn has ended.

    Parameters: progress - current plan observation; requested - current prompt epoch;
        completion - validated backend turn-end checkpoint.
    Returns: measured progress with an honest terminal outcome and skip explanation.
    """
    print(f'progress={progress} requested={requested} completion={completion}')
    if not requested or completion.get('requested_at_ns') != requested:
        print(progress)
        return progress
    missing = tuple(name for name, status in progress.tasks if status in {'pending', 'in_progress'})
    if not progress.tasks:
        result = WorkflowProgress(tasks=tuple((name, 'skipped') for name in PHASE_NAMES),
            ended=completion['outcome'], unreported=PHASE_NAMES,
            skip_reason='Turn ended without an updated workflow plan')
    else:
        tasks = tuple((name, 'skipped' if name in missing else status) for name, status in progress.tasks)
        steps = tuple(replace(step, status='skipped') if step.status in {'pending', 'in_progress'} else step
                      for step in progress.microsteps)
        result = replace(progress, tasks=tasks, microsteps=steps, ended=completion['outcome'],
            unreported=missing, skip_reason='Turn ended before these stages were reported complete')
    print(result)
    return result


def _read_current_workflow_plan(plan: Path, requested_at_ns: int) -> WorkflowProgress:
    """Read the current objective's plan independently of backend turn boundaries.

    A saved plan with parseable task rows is always shown as measured progress,
    even when the request checkpoint is newer than the last save: hiding it
    behind the awaiting label is what made a working session look stuck on
    ``Investigate``. The awaiting flag is only reported without tasks (empty,
    missing, oversized or unparseable plan); with tasks it still marks the plan
    as superseded for non-display consumers such as code summaries.

    Parameters: plan - absolute plan path; requested_at_ns - latest user-request plan checkpoint.
    Returns: parsed objective plan or explicit awaiting-plan progress.
    """
    print(f'plan={plan} requested_at_ns={requested_at_ns}')
    try:
        metadata = plan.stat()
        stale = bool(requested_at_ns and metadata.st_mtime_ns <= requested_at_ns)
        if metadata.st_size > PLAN_SIZE_LIMIT:
            result = WorkflowProgress(awaiting_update=bool(requested_at_ns))
            print(result)
            return result
        content = plan.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        result = WorkflowProgress(awaiting_update=bool(requested_at_ns))
        print(result)
        return result
    result = _parse_workflow_content(content)
    if result.tasks:
        if stale:
            result = replace(result, awaiting_update=True)
    elif requested_at_ns:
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
