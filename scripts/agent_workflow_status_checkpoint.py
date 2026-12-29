"""scripts/agent_workflow_status.py — checkpoint slice.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path




def workflow_checkpoint_due(plan: Path, requested_at_ns: int, now_ns: int) -> bool:
    """Check whether the active plan has missed its periodic reporting checkpoint.

    Parameters: plan - absolute path of the current unfinished plan;
        requested_at_ns - start time of its current request in nanoseconds; now_ns - current time in nanoseconds.
    Returns: whether both the request and its latest plan or subagent plan update are at least 15 minutes old.
    """
    print(f'plan={plan} requested_at_ns={requested_at_ns} now_ns={now_ns}')
    result = False
    if requested_at_ns and now_ns - requested_at_ns >= WORKFLOW_CHECKPOINT_INTERVAL_NS:
        try:
            updated_ns = max(path.stat().st_mtime_ns for path in (plan, *workflow_agent_plans(plan)))
            result = now_ns - updated_ns >= WORKFLOW_CHECKPOINT_INTERVAL_NS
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
    if result.tasks or result.microsteps:
        if stale:
            result = replace(result, awaiting_update=True)
    elif requested_at_ns:
        result = WorkflowProgress(awaiting_update=True)
    print(result)
    return result
