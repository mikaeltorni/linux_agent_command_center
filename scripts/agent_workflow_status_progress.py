"""scripts/agent_workflow_status.py — progress slice.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path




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
    print(f'tasks={len(tasks)} microsteps={len(microsteps)}')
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


def synthesize_phase_tasks(microsteps: tuple[WorkflowMicrostep, ...]) -> tuple[WorkflowTask, ...]:
    """Derive canonical outer phase rows when a saved plan keeps microsteps without Tasks.

    Parameters: microsteps - parsed and subagent-merged microstep rows in plan order.
    Returns: synthesized outer phase/status pairs matching Rust progress semantics.
    """
    print(f'microsteps={len(microsteps)}')
    if not microsteps:
        result: tuple[WorkflowTask, ...] = ()
        print(result)
        return result
    present = {step.phase for step in microsteps}
    if 'Establish worktree' in present:
        phases = SETUP_PHASE_NAMES
    elif 'Write documentation' in present:
        phases = PHASE_NAMES
    else:
        phases = PHASE_NAMES[:3]
    last_present = max(index for index, name in enumerate(phases) if name in present)
    synthesized: list[WorkflowTask] = []
    for index, name in enumerate(phases):
        own = [step for step in microsteps if step.phase == name]
        if own:
            status = 'skipped' if all(step.status == 'skipped' for step in own) else 'pending'
        elif index < last_present:
            status = 'skipped' if name == 'Write code' else 'complete'
        else:
            status = 'pending'
        synthesized.append((name, status))
    result = tuple(synthesized)
    print(result)
    return result


def read_workflow_progress(source: str | Path) -> WorkflowProgress:
    """Read one absolute plan safely and delegate its content parsing.

    Parameters: source - absolute project directory or session-plan path.
    Returns: measured progress or observed turn outcome, with unavailable reports identified.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    if not plan.is_absolute():
        result = WorkflowProgress()
        print(f"steps={len(result.microsteps)}")
        return result
    request = read_workflow_request(plan)
    requested_at_ns = request.get('requested_at_ns', 0)
    plan_requested_at_ns = request.get('plan_requested_at_ns', 0)
    progress = _read_current_workflow_plan(plan, plan_requested_at_ns)
    if progress.tasks or progress.microsteps:
        progress = merge_agent_plans(plan, progress, plan_requested_at_ns)
        tasks = progress.tasks or synthesize_phase_tasks(progress.microsteps)
        progress = replace(progress, tasks=effective_phase_tasks(tasks, progress.microsteps))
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
    print(f"steps={len(result.microsteps)}")
    return result
