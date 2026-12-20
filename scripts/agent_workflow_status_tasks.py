"""scripts/agent_workflow_status.py — tasks slice.
"""
from __future__ import annotations

from pathlib import Path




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
