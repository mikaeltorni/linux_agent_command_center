"""Read workflow plans from the launch project's temporary directory.

Wrapped sessions use their own ``tmp/workflow/<session-id>.md``. Older or
unwrapped sessions retain ``tmp/workflow.md``. ACC never rewrites agent plans.
"""

from __future__ import annotations

from pathlib import Path


WorkflowTask = tuple[str, str]


def _plan_path(source: str | Path) -> Path:
    """Resolve a project directory or an explicit session plan file."""
    path = Path(source)
    return path if path.suffix == ".md" else path / "tmp" / "workflow.md"


def read_workflow_tasks(source: str | Path) -> tuple[WorkflowTask, ...]:
    """Read the skill's ordered four-row task table from one plan file.

    Args:
        source: Absolute launch project directory or session-specific Markdown file.
    """
    plan = _plan_path(source)
    if not plan.is_absolute():
        return ()
    try:
        if plan.stat().st_size > 64_000:
            return ()
        content = plan.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ()
    in_tasks = False
    tasks: list[WorkflowTask] = []
    for line in content.splitlines():
        if line.strip() == "## Tasks":
            in_tasks = True
            continue
        if not in_tasks:
            continue
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|", 3)]
        if len(cells) != 4 or not cells[0].isdigit():
            continue
        task, status = cells[1].strip()[:60], cells[2]
        if task and status in {"pending", "in_progress", "complete", "skipped"}:
            tasks.append((task, status))
        if len(tasks) == 4:
            break
    return tuple(tasks)


def workflow_stage(tasks: tuple[WorkflowTask, ...]) -> str:
    """Return the active row, then next pending row, then completed state."""
    for task, status in tasks:
        if status == "in_progress":
            return task
    pending = next((task for task, status in tasks if status == "pending"), "")
    completed = any(status == "complete" for _, status in tasks)
    return pending or ("Complete" if completed else "")


def read_workflow_stage(source: str | Path) -> str:
    """Return the current stage for the legacy single-line panel contract."""
    return workflow_stage(read_workflow_tasks(source))
