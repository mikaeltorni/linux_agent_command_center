"""Read phase and concrete microstep progress from one launch-project plan.

Wrapped sessions use ``tmp/workflow/<session-id>.md``; legacy sessions use
``tmp/workflow.md``. Readers never rewrite agent plans or invent progress.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

WorkflowTask = tuple[str, str]
PHASE_NAMES = ('Plan', 'Establish worktree', 'Write code', 'Write documentation')
STATUSES = frozenset({'pending', 'in_progress', 'complete', 'skipped'})


@dataclass(frozen=True)
class WorkflowMicrostep:
    """One concrete action within a workflow phase."""

    step: int
    phase: str
    action: str
    status: str
    evidence: str


@dataclass(frozen=True)
class WorkflowProgress:
    """A single consistent read of phase and microstep tables."""

    tasks: tuple[WorkflowTask, ...] = ()
    microsteps: tuple[WorkflowMicrostep, ...] = ()

    @property
    def stage(self) -> str:
        """Return the current phase without guessing from elapsed time."""
        return workflow_stage(self.tasks)

    def phase_counts(self, phase: str) -> tuple[int, int]:
        """Count completed actions and actionable total, excluding skipped work."""
        steps = [s for s in self.microsteps if s.phase == phase and s.status != 'skipped']
        return sum(s.status == 'complete' for s in steps), len(steps)

    @property
    def counts(self) -> tuple[int, int]:
        """Count completed/total actions across enabled phases; legacy rows count once."""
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
        return completed, total

    @property
    def label(self) -> str:
        """Show the current phase and its real completed/total microstep count."""
        stage = self.stage
        completed, total = self.phase_counts(stage)
        return f'{stage} {completed} out of {total}' if total else stage


def _plan_path(source: str | Path) -> Path:
    """Resolve a project directory or an explicit session plan file."""
    path = Path(source)
    return path if path.suffix == '.md' else path / 'tmp' / 'workflow.md'


def read_workflow_progress(source: str | Path) -> WorkflowProgress:
    """Read both tables safely from an absolute project or session Markdown path."""
    plan = _plan_path(source)
    if not plan.is_absolute():
        return WorkflowProgress()
    try:
        if plan.stat().st_size > 64_000:
            return WorkflowProgress()
        content = plan.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return WorkflowProgress()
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
        elif section == '## Microsteps' and len(cells) == 5 and cells[0].isdigit():
            try:
                step = int(cells[0])
            except ValueError:
                continue
            phase, action, status, evidence = cells[1:]
            if (step > 0 and step not in seen and phase in PHASE_NAMES
                    and action and status in STATUSES):
                seen.add(step)
                microsteps.append(WorkflowMicrostep(step, phase, action, status, evidence))
    return WorkflowProgress(tuple(tasks), tuple(microsteps))


def read_workflow_tasks(source: str | Path) -> tuple[WorkflowTask, ...]:
    """Return phase rows for existing callers and legacy plans."""
    return read_workflow_progress(source).tasks


def workflow_stage(tasks: tuple[WorkflowTask, ...]) -> str:
    """Return the active row, then next pending row, then completed state."""
    for task, status in tasks:
        if status == 'in_progress':
            return task
    pending = next((task for task, status in tasks if status == 'pending'), '')
    completed = any(status == 'complete' for _, status in tasks)
    return pending or ('Complete' if completed else '')


def read_workflow_stage(source: str | Path) -> str:
    """Return the current stage for the legacy single-line panel contract."""
    return read_workflow_progress(source).stage
