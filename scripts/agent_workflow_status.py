"""Read measured phases and per-feature cycles from one launch-project plan.

Wrapped sessions use ``tmp/workflow/<session-id>.md``; legacy sessions use
``tmp/workflow.md``. Readers never rewrite plans or invent progress.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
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


def _workflow_action_label(phase: str, cycles: list[WorkflowMicrostep]) -> str:
    """Number feature cycles consecutively after the two setup phases.

    Parameters: phase - active outer phase; cycles - accepted code-cycle rows in plan order.
    Returns: current numbered action/feature or the compatible outer phase caption.
    """
    print(f'phase={phase} cycles={cycles}')
    features = list(dict.fromkeys(s.feature for s in cycles))
    actionable = [s for s in cycles if s.status in {'in_progress', 'pending'}]
    current = next((s for s in actionable if s.status == 'in_progress'), None)
    current = current or next(iter(actionable), None)
    if phase == 'Write code' and current is not None:
        major = PHASE_NAMES.index('Write code') + 1 + features.index(current.feature)
        substep = current.stage.rsplit('.', 1)[1]
        result = f'{major}.{substep} {STAGE_LABELS[current.stage]} · {current.feature}'
    elif cycles and phase in PHASE_NAMES:
        major = PHASE_NAMES.index(phase) + 1
        if phase == 'Write documentation':
            major += len(features) - 1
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

    @property
    def stage(self) -> str:
        """Return the active outer phase.

        Parameters: self - measured plan progress.
        Returns: active, pending or completed phase label.
        """
        print(f'self={object.__repr__(self)}')
        result = workflow_stage(self.tasks)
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
    try:
        if plan.stat().st_size > 64_000:
            result = WorkflowProgress()
            print(result)
            return result
        content = plan.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        result = WorkflowProgress()
        print(result)
        return result
    result = _parse_workflow_content(content)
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
