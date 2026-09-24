"""Read the workflow skill's project-local plan for terminal status displays.

The source is always ``<launch-project>/tmp/workflow.md``. Agents own updates
to that file; ACC only reads it and never creates or rewrites task state.
"""

from __future__ import annotations

from pathlib import Path


def read_workflow_stage(project_path: str | Path) -> str:
    """Return the active task name, or an empty string when no plan is readable.

    Args:
        project_path: Absolute launch repository directory recorded for a session.
    """
    project = Path(project_path)
    if not project.is_absolute():
        return ""
    plan = project / "tmp" / "workflow.md"
    try:
        if plan.stat().st_size > 64_000:
            return ""
        content = plan.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    in_tasks = False
    pending = ""
    completed = False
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
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4 or not cells[0].isdigit():
            continue
        task, status = cells[1], cells[2]
        if status == "in_progress":
            return task[:60]
        if status == "pending" and not pending:
            pending = task[:60]
        if status == "complete":
            completed = True
    return pending or ("Complete" if completed else "")
