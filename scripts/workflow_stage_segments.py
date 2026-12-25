"""Consolidated equal-width stage segments for measured workflow plans."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, replace
from functools import lru_cache
from functools import lru_cache

from agent_workflow_status import (
    CYCLE_PHASES, WorkflowMicrostep, WorkflowProgress, is_code_stage, workflow_code_cycles,
    workflow_code_roles, workflow_cycle_steps,
)


STAGE_DESCRIPTIONS = {
    'Investigate': 'Inspect code and logs; reproduce the issue',
    'Plan': 'Choose the change, scope and verification checks',
    'Establish worktree': 'Create an isolated task checkout',
    'Write documentation': 'Update, verify and commit the README',
}
WRITE_CODE_DESCRIPTION = 'Write tests, code, test and commit each feature'
PHASE_RGB = {
    'Investigate': (151, 196, 111),
    'Plan': (92, 168, 255),
    'Establish worktree': (174, 129, 255),
    'Write code': (55, 211, 190),
    'Write documentation': (238, 171, 87),
}
PHASE_HEX = {
    phase: '#{:02x}{:02x}{:02x}'.format(*rgb)
    for phase, rgb in PHASE_RGB.items()
}
STAGE_STATUS_MARKERS = {
    'complete': '✓',
    'in_progress': '▶',
    'pending': '○',
    'skipped': '⊘',
}
FAILED_RUN_MARKER = '✗'


@dataclass(frozen=True)
class WorkflowStage:
    """One consolidated stage displayed as an equal-width progress bar block."""

    phase: str
    stage: str
    label: str
    description: str
    status: str
    completed: int
    total: int
    steps: tuple[tuple[str, str], ...] = ()
    feature: str = ''


def _stage_status(phase_status: str, steps: tuple[WorkflowMicrostep, ...], unreported: bool = False) -> str:
    """Derive one aggregate status for the microsteps sharing a stage.

    Parameters: phase_status - reconciled outer task status; steps - all measured
        microsteps belonging to this consolidated stage; unreported - whether a
        skipped outer phase only lacked its end-of-turn progress report.
    Returns: complete, in_progress, pending or skipped.
    """
    print(f'phase_status={phase_status} steps=<{len(steps)} actions> unreported={unreported}')
    if phase_status == 'skipped' and not unreported:
        result = 'skipped'
    elif not steps:
        result = phase_status
    else:
        enabled = [step for step in steps if step.status != 'skipped']
        if not enabled:
            result = 'skipped'
        elif any(step.status == 'in_progress' for step in enabled):
            result = 'in_progress'
        elif all(step.status == 'complete' for step in enabled):
            result = 'complete'
        elif phase_status == 'skipped':
            result = 'skipped'
        else:
            result = 'pending'
    print(result)
    return result


def _stage_counts(steps: tuple[WorkflowMicrostep, ...]) -> tuple[int, int]:
    """Count actionable actions for one consolidated stage.

    Parameters: steps - measured microsteps belonging to this stage.
    Returns: completed and enabled action counts, excluding skipped rows.
    """
    print(f'steps=<{len(steps)} actions>')
    result = (sum(step.status == 'complete' for step in steps),
              sum(step.status != 'skipped' for step in steps))
    print(result)
    return result


CODE_STEP_LABELS = {'worktree': 'Worktree', 'tests': 'Tests', 'code': 'Implementation', 'test': 'Testing',
                    'debug': 'Debugging', 'commit': 'Commit'}
DOCUMENTATION_STEP_LABELS = {'worktree': 'Worktree', 'tests': 'Checks', 'code': 'Writing', 'test': 'Verification',
                             'debug': 'Corrections', 'commit': 'Commit'}


def _code_steps(phase_status: str, steps: tuple[WorkflowMicrostep, ...],
                unreported: bool, labels: dict[str, str] = CODE_STEP_LABELS,
                ) -> tuple[tuple[tuple[str, str], ...], str]:
    """Collect the measured cycle steps once for the bar and its text markers.

    One cycle keeps every numbered step, so a repair loop stays visible. Several
    cycles share one part per kind of step.
    Parameters: phase_status - outer phase status; steps - actions across features;
        unreported - whether the outer status reflects a missing final report;
        labels - displayed name for each kind of step.
    Returns: ordered pairs of step ID and status, and their marked names; the pairs
        are empty and the text is general for legacy plans.
    """
    print(f'phase_status={phase_status} steps=<{len(steps)} actions> unreported={unreported} labels={labels}')
    cycles = [step for step in steps if is_code_stage(step.stage)]
    roles = workflow_code_roles(cycles)
    single = len({step.feature for step in cycles}) == 1 and len(workflow_code_cycles(cycles)) == 1
    if single:
        groups = [(step.stage, roles[step.step], (step,)) for step in cycles]
    else:
        present = [role for role in CODE_STEP_LABELS if role in roles.values()]
        groups = [(f'3.{number}', role, tuple(s for s in cycles if roles[s.step] == role))
                  for number, role in enumerate(present, start=0 if 'worktree' in present else 1)]
    parts, names = [], []
    for index, (key, role, group) in enumerate(groups):
        status = _stage_status(phase_status, group, unreported)
        repaired = single and role == 'test' and status == 'complete' and index + 1 < len(groups)
        failed = repaired and groups[index + 1][1] == 'debug'
        parts.append((key, status))
        names.append(f'{FAILED_RUN_MARKER if failed else STAGE_STATUS_MARKERS[status]} {labels[role]}')
    result = (tuple(parts), ' · '.join(names) or WRITE_CODE_DESCRIPTION)
    print(result)
    return result


def workflow_bar_spans(segments, width):
    """Divide equal phase slots into smaller steps without widening the phase.

    Parameters: segments - ordered phase records with measured steps; width - available
        pixels as an integer for Kitty or fractional canvas units for AFK.
    Returns: start, end, phase and status for each visible part of the track.
    """
    print(f'segments={segments} width={width}')
    count = len(segments)
    if not count or width <= 0:
        print([])
        return []
    # Older snapshots can still contain several top-level rows per phase.
    gaps = [7 if (a.phase, a.feature) != (b.phase, b.feature) else 2
            for a, b in zip(segments, segments[1:])]
    if width < count * 3 + sum(gaps):
        gaps = [1] * (count - 1)
    if width < count + sum(gaps):
        gaps = [0] * (count - 1)
    usable = width - sum(gaps)
    spans = []
    left = inset = 0
    for index, segment in enumerate(segments):
        steps = segment.steps
        right = usable * (index + 1) / count + inset
        if isinstance(width, int):
            right = int(right)
        size = right - left
        if len(steps) > 1 and size >= len(steps):
            gap = min(2, (size - len(steps)) // (len(steps) - 1))
            fill = size - gap * (len(steps) - 1)
            start = left
            for i, (_, step_status) in enumerate(steps, 1):
                end = right if i == len(steps) else left + fill * i // len(steps) + gap * (i - 1)
                spans.append((start, end, segment.phase, step_status))
                start = end + gap
        elif size > 0:
            spans.append((left, right, segment.phase, segment.status))
        if index < len(gaps):
            inset += gaps[index]
            left = right + gaps[index]
    print(spans)
    return spans


def _phase_steps(phase: str, phase_status: str, steps: tuple[WorkflowMicrostep, ...],
                 unreported: bool) -> tuple[tuple[tuple[str, str], ...], str]:
    """Describe one phase's steps, splitting only numbered feature cycles.

    Parameters: phase - outer phase name; phase_status - its status; steps - its actions;
        unreported - whether the outer status reflects a missing final report.
    Returns: ordered pairs of step ID and status, and the explanatory text.
    """
    print(f'phase={phase} phase_status={phase_status} steps=<{len(steps)} actions> unreported={unreported}')
    if phase == 'Write code':
        result = _code_steps(phase_status, steps, unreported)
    elif workflow_cycle_steps(steps, 'Write documentation'):
        result = _code_steps(phase_status, steps, unreported, DOCUMENTATION_STEP_LABELS)
    else:
        result = (), STAGE_DESCRIPTIONS[phase]
    print(result)
    return result


@lru_cache(maxsize=256)
@lru_cache(maxsize=256)
def workflow_progress_blocks(progress: WorkflowProgress) -> tuple[WorkflowStage, ...]:
    """Split the code and documentation phases into one bar block per requested feature.

    Documentation rows outside a feature, such as the final README check, share
    one closing block.
    Parameters: progress - measured workflow tasks and microsteps.
    Returns: ordered bar blocks; a phase with fewer than two groups keeps one block.
    """
    print(f'progress=<{len(progress.microsteps)} actions>')
    result: list[WorkflowStage] = []
    for stage in workflow_stage_segments(progress):
        rows = tuple(step for step in progress.microsteps if step.phase == stage.phase)
        features = list(dict.fromkeys(step.feature for step in workflow_cycle_steps(rows, stage.phase)))
        if stage.phase == 'Write documentation' and any(not is_code_stage(step.stage) for step in rows):
            features.append('-')
        if stage.phase not in CYCLE_PHASES or len(features) < 2:
            result.append(stage)
            continue
        phase_status = dict(progress.tasks)[stage.phase]
        unreported = stage.phase in progress.unreported
        for feature in features:
            steps = tuple(step for step in rows if step.feature == feature)
            completed, total = _stage_counts(steps)
            parts, description = _phase_steps(stage.phase, phase_status, steps, unreported)
            result.append(replace(
                stage, feature='' if feature == '-' else feature, description=description,
                status=_stage_status(phase_status, steps, unreported),
                completed=completed, total=total, steps=parts,
            ))
    blocks = tuple(result)
    print(blocks)
    return blocks


def workflow_stage_segments(progress: WorkflowProgress) -> tuple[WorkflowStage, ...]:
    """Group all measured actions into one equal-width block per phase.

    Parameters: progress - measured workflow tasks and microsteps.
    Returns: ordered phase blocks with counts and inline code step markers.
    """
    print(f'progress=<{len(progress.microsteps)} actions>')
    result: list[WorkflowStage] = []
    seen: set[str] = set()
    for phase, phase_status in progress.tasks:
        if phase in seen:
            continue
        seen.add(phase)
        unreported = phase in progress.unreported
        steps = tuple(step for step in progress.microsteps if step.phase == phase)
        completed, total = _stage_counts(steps)
        parts, description = _phase_steps(phase, phase_status, steps, unreported)
        result.append(WorkflowStage(
            phase=phase, stage='', label=phase, description=description,
            status=_stage_status(phase_status, steps, unreported),
            completed=completed, total=total, steps=parts,
        ))
    result_tuple = tuple(result)
    print(result_tuple)
    return result_tuple


def workflow_stage_payload(stage: WorkflowStage) -> dict:
    """Serialize one consolidated stage for the task menu and AFK display.

    Parameters: stage - consolidated stage dataclass.
    Returns: phase, status, label, description and any feature and measured step statuses.
    """
    print(f'stage={stage}')
    result = {
        'phase': stage.phase,
        'status': stage.status,
        'label': stage.label,
        'description': stage.description,
    }
    if stage.steps:
        result['steps'] = dict(stage.steps)
    if stage.feature:
        result['feature'] = stage.feature
    if stage.stage:
        result['stage'] = stage.stage
    print(result)
    return result


def workflow_payload_stages(segments) -> tuple[WorkflowStage, ...]:
    """Rebuild consolidated stage records from published workflow metadata.

    Parameters: segments - segment dictionaries published by the status bar payload.
    Returns: consolidated stages with published copy or catalog fallback copy.
    """
    print(f'segments={segments}')
    items = segments if isinstance(segments, (list, tuple)) else ()
    result: list[WorkflowStage] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        stage = str(item.get('stage') or '')
        phase = str(item.get('phase') or '')
        measured = item.get('steps')
        parts = ()
        if phase in CYCLE_PHASES and isinstance(measured, dict):
            parts = tuple((key, measured[key]) for key in sorted(filter(is_code_stage, measured),
                                                                 key=lambda key: int(key.partition('.')[2])))
        label = str(item.get('label') or phase)
        description = str(
            item.get('description') or STAGE_DESCRIPTIONS.get(stage)
            or STAGE_DESCRIPTIONS.get(phase) or WRITE_CODE_DESCRIPTION
        )
        result.append(WorkflowStage(
            phase=phase, stage=stage, label=label, description=description,
            status=str(item.get('status') or 'pending'), completed=0, total=0, steps=parts,
            feature=str(item.get('feature') or ''),
        ))
    result_tuple = tuple(result)
    print(result_tuple)
    return result_tuple


def workflow_stage_text_lines(stages: tuple[WorkflowStage, ...], width: int = 64) -> list[str]:
    """Format each stage's marker, label and explanatory sentence for panels.

    Parameters: stages - ordered consolidated workflow stages; width - maximum
        characters per rendered line.
    Returns: lines wrapped to the requested width, one marker entry per stage.
    """
    print(f'stages={stages} width={width}')
    lines: list[str] = []
    for stage in stages:
        marker = STAGE_STATUS_MARKERS.get(stage.status, '○')
        prefix = f'{marker} {stage.label} · '
        lines.extend(textwrap.wrap(prefix + stage.description, width=max(16, int(width)),
                                   subsequent_indent='  '))
    print(lines)
    return lines


def workflow_payload_stage_lines(segments, width: int = 64) -> list[str]:
    """Format published workflow segments as wrapped stage explanation lines.

    Parameters: segments - segment dictionaries published by the status bar payload;
        width - maximum characters per rendered line.
    Returns: wrapped marker, label and description lines for each stage.
    """
    print(f'segments={segments} width={width}')
    result = workflow_stage_text_lines(workflow_payload_stages(segments), width)
    print(result)
    return result
