"""Consolidated equal-width stage segments for measured workflow plans."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass

from agent_workflow_status import STAGE_LABELS, WorkflowMicrostep, WorkflowProgress


STAGE_DESCRIPTIONS = {
    'Investigate': 'Inspect code and logs; reproduce the issue',
    'Plan': 'Choose the change, scope and verification checks',
    'Establish worktree': 'Create an isolated task checkout',
    '3.1': 'Write or update tests for each feature',
    '3.2': 'Implement each feature and run its checks',
    '3.3': 'Commit and deliver each feature locally',
    'Write documentation': 'Update, verify and commit the README',
}
WRITE_CODE_DESCRIPTION = 'Write tests, implement and commit each feature'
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


def workflow_stage_segments(progress: WorkflowProgress) -> tuple[WorkflowStage, ...]:
    """Collapse repeated setup and repeated code stages into stable display blocks.

    Parameters: progress - measured workflow tasks and microsteps.
    Returns: one segment per outer setup phase, one per code stage 3.1-3.3, and
    one for documentation.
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
        if phase == 'Write code':
            staged = tuple(step for step in steps if step.stage in STAGE_LABELS)
            if staged:
                for stage in STAGE_LABELS:
                    group = tuple(step for step in staged if step.stage == stage)
                    if not group:
                        continue
                    completed, total = _stage_counts(group)
                    result.append(WorkflowStage(
                        phase=phase, stage=stage, label=STAGE_LABELS[stage],
                        description=STAGE_DESCRIPTIONS[stage],
                        status=_stage_status(phase_status, group, unreported),
                        completed=completed, total=total,
                    ))
                unstaged = tuple(step for step in steps if step.stage not in STAGE_LABELS)
                if unstaged:
                    completed, total = _stage_counts(unstaged)
                    result.append(WorkflowStage(
                        phase=phase, stage='', label=phase, description=WRITE_CODE_DESCRIPTION,
                        status=_stage_status(phase_status, unstaged, unreported),
                        completed=completed, total=total,
                    ))
            else:
                completed, total = _stage_counts(steps)
                result.append(WorkflowStage(
                    phase=phase, stage='', label=phase, description=WRITE_CODE_DESCRIPTION,
                    status=_stage_status(phase_status, steps, unreported),
                    completed=completed, total=total,
                ))
        else:
            completed, total = _stage_counts(steps)
            result.append(WorkflowStage(
                phase=phase, stage='', label=phase,
                description=STAGE_DESCRIPTIONS[phase],
                status=_stage_status(phase_status, steps, unreported),
                completed=completed, total=total,
            ))
    result_tuple = tuple(result)
    print(result_tuple)
    return result_tuple


def workflow_stage_payload(stage: WorkflowStage) -> dict:
    """Serialize one consolidated stage for the task menu and AFK display.

    Parameters: stage - consolidated stage dataclass.
    Returns: plain dictionary carrying phase, status, label and description.
    """
    print(f'stage={stage}')
    result = {
        'phase': stage.phase,
        'status': stage.status,
        'label': stage.label,
        'description': stage.description,
    }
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
        label = str(item.get('label') or STAGE_LABELS.get(stage) or phase)
        description = str(
            item.get('description') or STAGE_DESCRIPTIONS.get(stage)
            or STAGE_DESCRIPTIONS.get(phase) or WRITE_CODE_DESCRIPTION
        )
        result.append(WorkflowStage(
            phase=phase, stage=stage, label=label, description=description,
            status=str(item.get('status') or 'pending'), completed=0, total=0,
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
