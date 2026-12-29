"""scripts/agent_workflow_status.py — model slice.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache




@dataclass(frozen=True)
class WorkflowMicrostep:
    """One concrete action, optionally identified by feature, numbered stage and agent owner."""

    step: int
    phase: str
    action: str
    status: str
    evidence: str
    feature: str = ''
    stage: str = ''
    owner: str = 'A1'


def workflow_phase_order(tasks: tuple[WorkflowTask, ...]) -> tuple[str, ...]:
    """Choose the display order associated with the saved task format.

    Parameters: tasks - parsed outer workflow rows.
    Returns: the current order, the order with an outer worktree row, or the archived plan-second order.
    """
    print(f'tasks={len(tasks)}')
    names = {phase for phase, _ in tasks}
    if INVESTIGATE_PHASE not in names:
        result = LEGACY_PHASE_NAMES
    elif 'Establish worktree' not in names and 'Write documentation' not in names:
        result = PHASE_NAMES[:3]
    else:
        result = SETUP_PHASE_NAMES if 'Establish worktree' in names else PHASE_NAMES
    print(result)
    return result


def workflow_feature_numbers(cycles: list[WorkflowMicrostep], phases: tuple[str, ...]) -> dict[str, int]:
    """Map distinct feature cycles to their stable displayed major numbers.

    Parameters: cycles - parsed code-cycle rows in plan order; phases - plan's display order.
    Returns: one display number per feature, starting at Write code.
    """
    print(f'cycles={len(cycles)} phases={phases}')
    features = dict.fromkeys(s.feature for s in cycles)
    result = {feature: number for number, feature in enumerate(features, phases.index('Write code') + 1)}
    print(f"count={len(result)}")
    return result


def workflow_current_code_step(cycles: list[WorkflowMicrostep]) -> WorkflowMicrostep | None:
    """Select the running code-cycle step, falling back to its first pending step.

    Parameters: cycles - accepted code-cycle rows in plan order.
    Returns: the current actionable step, or None when all cycles are finished.
    """
    print(f'cycles={len(cycles)}')
    actionable = [s for s in cycles if s.status in {'in_progress', 'pending'}]
    result = next((s for s in actionable if s.status == 'in_progress'), None)
    result = result or next(iter(actionable), None)
    print(result)
    return result


@lru_cache(maxsize=1024)
def is_code_stage(stage: str) -> bool:
    """Recognize one numbered step of a feature's code cycle.

    Parameters: stage - Stage cell from the plan.
    Returns: whether the cell is 3.0, 3.1 and so on without extra words.
    """
    print(f'stage={stage}')
    result = re.fullmatch(r'3\.(?:0|[1-9][0-9]*)', stage, re.ASCII) is not None
    print(result)
    return result


def _code_step_number(step: WorkflowMicrostep) -> int:
    """Read a code step's place in its cycle.

    Parameters: step - accepted code-cycle row.
    Returns: the number after 3.
    """
    print(f'step={step.stage}')
    result = int(step.stage.partition('.')[2])
    print(result)
    return result


def workflow_code_cycles(steps: list[WorkflowMicrostep]) -> list[list[WorkflowMicrostep]]:
    """Separate one feature's repeated cycles, each starting again at 3.0 or 3.1.

    Parameters: steps - accepted code rows of one feature in plan order.
    Returns: the feature's cycles in plan order.
    """
    print(f'steps={len(steps)}')
    result: list[list[WorkflowMicrostep]] = []
    for step in steps:
        if not result or _code_step_number(step) <= _code_step_number(result[-1][-1]):
            result.append([])
        result[-1].append(step)
    print(f"count={len(result)}")
    return result


def is_resolver_step(step: WorkflowMicrostep) -> bool:
    """Identify a final integration attempt by stage and the first Action word.
    Parameters: step - parsed plan row.
    Returns: whether the row ends a Docs, Commit and Resolver group.
    """
    print("step=<workflow row>")
    words = step.action.split(maxsplit=1)
    number = _code_step_number(step) if is_code_stage(step.stage) else 0
    result = number >= 6 and number % 3 == 0 and bool(words) and words[0].rstrip(':').lower() == 'resolver'
    print(result)
    return result


def _code_role(number: int, total: int, resolvers: set[int]) -> str:
    """Name a step by its place in the test, debug and commit loop.

    Parameters: number - stage index; total - last index; resolvers - integration attempt indices.
    Returns: the role for the caption, including docs and resolver.
    """
    print(f'number={number} total={total} resolvers={resolvers}')
    if number <= 2:
        result = ('worktree', 'tests', 'code')[number]
    elif number + (-number % 3) in resolvers:
        result = ('resolver', 'docs', 'commit')[number % 3]
    elif number == total and (total == 3 or total % 3 == 1):
        # Plans saved before the testing step commit at 3.3.
        result = 'commit'
    else:
        result = ('debug', 'code', 'test')[(number - 1) % 3]
    print(result)
    return result


def workflow_code_roles(cycles: list[WorkflowMicrostep]) -> dict[int, str]:
    """Name every code row, including repairs after a failed test run.

    Parameters: cycles - accepted code-cycle rows of all features in plan order.
    Returns: microstep IDs mapped to their display roles, including repeated integration attempts.
    """
    print(f'cycles={len(cycles)}')
    features: dict[str, list[WorkflowMicrostep]] = {}
    for step in cycles:
        features.setdefault(step.feature, []).append(step)
    result = {}
    for steps in features.values():
        for cycle in workflow_code_cycles(steps):
            total = _code_step_number(cycle[-1])
            resolvers = {_code_step_number(step) for step in cycle if is_resolver_step(step)}
            result.update({step.step: _code_role(_code_step_number(step), total, resolvers) for step in cycle})
    print(result)
    return result


def workflow_cycle_steps(microsteps: tuple[WorkflowMicrostep, ...], phase: str) -> list[WorkflowMicrostep]:
    """Select one phase's numbered feature-cycle rows.

    Parameters: microsteps - accepted rows in plan order; phase - outer phase name.
    Returns: the phase's rows staged 3.1, 3.2 and so on.
    """
    print(f'microsteps={len(microsteps)} phase={phase}')
    result = [s for s in microsteps if s.phase == phase and is_code_stage(s.stage)]
    print(f"count={len(result)}")
    return result


def _documentation_steps(microsteps: tuple[WorkflowMicrostep, ...]) -> list[WorkflowMicrostep]:
    """Order documentation work with feature cycles before the closing README rows.

    Parameters: microsteps - accepted rows in plan order.
    Returns: numbered documentation rows, then the remaining documentation rows.
    """
    print(f'microsteps={len(microsteps)}')
    docs = [s for s in microsteps if s.phase == 'Write documentation']
    result = sorted(docs, key=lambda s: not is_code_stage(s.stage))
    print(f"count={len(result)}")
    return result


def _documentation_label(docs: list[WorkflowMicrostep], major: int) -> str:
    """Number the active documentation feature after the features before it.

    Parameters: docs - ordered documentation rows; major - the phase's first display number.
    Returns: a numbered phase caption, with the substep while a feature cycle runs.
    """
    print(f'docs={docs} major={major}')
    current = workflow_current_code_step(docs)
    substep = ''
    if current is not None:
        major += list(dict.fromkeys(s.feature for s in docs)).index(current.feature)
        if is_code_stage(current.stage):
            substep = f'.{_code_step_number(current)}'
    result = f'{major}{substep} Write documentation'
    print(result)
    return result


def _workflow_action_label(phase: str, cycles: list[WorkflowMicrostep], phases: tuple[str, ...],
                           docs: list[WorkflowMicrostep]) -> str:
    """Number setup phases and feature cycles for the current plan format.

    Parameters: phase - active outer phase; cycles - accepted code-cycle rows in plan order;
        phases - plan's display order; docs - ordered documentation rows.
    Returns: current numbered action or the compatible outer phase caption.
    """
    print(f'phase={phase} cycles={len(cycles)} phases={phases} docs={docs}')
    numbers = workflow_feature_numbers(cycles, phases)
    current = workflow_current_code_step(cycles)
    if phase == 'Write code' and current is not None:
        major = numbers[current.feature]
        substep = current.stage.rsplit('.', 1)[1]
        result = f'{major}.{substep} {STAGE_LABELS[workflow_code_roles(cycles)[current.step]]}'
    elif phase in phases and (cycles or phases != LEGACY_PHASE_NAMES):
        major = phases.index(phase) + 1
        result = f'{major} {phase}'
        if phase == 'Write documentation':
            result = _documentation_label(docs, major + max(0, len(numbers) - 1))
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
        cycles = workflow_cycle_steps(self.microsteps, 'Write code')
        numbers = workflow_feature_numbers(cycles, workflow_phase_order(self.tasks)) if cycles else {}
        roles = workflow_code_roles(cycles)
        groups: dict[tuple[str, str], list[WorkflowMicrostep]] = {}
        for step in self.microsteps:
            if step.status == 'skipped' and tasks.get(step.phase) != 'skipped':
                role = roles.get(step.step, '')
                key = (role, '') if role else ('', step.action)
                groups.setdefault(key, []).append(step)
        hidden = 0
        for index, ((role, action), steps) in enumerate(groups.items()):
            if index >= SKIPPED_STEP_PREVIEW_LIMIT:
                hidden += len(steps)
                continue
            label = STAGE_LABELS[role] if role else action
            if len(steps) > 1:
                label += f' ×{len(steps)}'
            elif role:
                label = f"{numbers[steps[0].feature]}.{steps[0].stage.partition('.')[2]} {label}"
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
        print(f"count={len(result)}")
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
        print(f"count={len(result)}")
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
        cycles = workflow_cycle_steps(self.microsteps, 'Write code')
        phases = workflow_phase_order(self.tasks)
        docs = _documentation_steps(self.microsteps)
        label = _workflow_action_label(phase, cycles, phases, docs)
        if phase == 'Write documentation' and len(docs) > 1:
            current = workflow_current_code_step(docs)
            if current is not None:
                label += f' · {current.action}'
        separator = ' · ' if cycles or phases != LEGACY_PHASE_NAMES else ' '
        result = f'{label}{separator}{completed} out of {total}' if total else label
        if self.checkpoint_due:
            result += ' · Plan update overdue'
        print(result)
        return result
