"""Project naming, task text, and terminal-title context for the agent tracker."""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

from acc_logging_utils import get_logger

logger = get_logger(__name__)

COMMIT_TTS_MESSAGE_TEMPLATE = "{project_name} commit complete"
TEST_TTS_MESSAGE_TEMPLATE = "{project_name} test"


def human_project_name(path: str) -> str:
    """Convert a project path into a display name."""
    name = Path(path).name or path
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:] if words else "Project"


def project_folder_name(project_path: str = "") -> str:
    """Return the current project folder name for spoken context."""
    path_text = (project_path or "").strip()
    if not path_text:
        return "Project"
    try:
        name = Path(path_text).expanduser().name.strip()
    except Exception:
        name = ""
    if not name or name in {".", ".."}:
        name = Path(path_text).name.strip()
    return name or human_project_name(project_path)


def normalize_task_description(task_description: str | None) -> str:
    """Normalize task text for spoken completion announcements."""
    return " ".join((task_description or "").split()) if isinstance(task_description, str) else ""


def task_description_from_command(command: str) -> str:
    """Extract the likely user-facing prompt from a launcher command string."""
    try:
        parts = shlex.split(command)
    except ValueError:
        logger.debug("Unbalanced quotes in command; using raw text: %r", command)
        return normalize_task_description(command)
    if not parts:
        return ""
    executable = Path(parts[0]).name.lower()
    if executable in {"codex", "qwen", "api"} and len(parts) > 1:
        return normalize_task_description(" ".join(parts[1:]))
    return normalize_task_description(command)


def git_summary_for_project(project_path: str | None = "") -> str | None:
    """Return a compact Git branch label for Kitty titles and status."""
    if not project_path or str(project_path).strip() in {"", "."}:
        return None
    cwd = str(Path(project_path).expanduser().resolve())
    try:
        branch_result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("git branch lookup failed for %s: %s", cwd, exc)
        return None
    branch = (branch_result.stdout or "").strip() if branch_result.returncode == 0 else ""
    if not branch:
        logger.debug("No git branch resolved for %s (rc=%s)", cwd, branch_result.returncode)
        return None
    return branch if branch != "HEAD" else "detached"


def project_git_context(project_path: str | None = "") -> str:
    """Return the visible project/Git context used in terminal titles."""
    label = human_project_name(project_path or "")
    git_summary = git_summary_for_project(project_path or "")
    if not git_summary:
        return label
    return f"{label} · {git_summary}"


def prompt_title_with_git_context(prompt: str, project_path: str | None = "") -> str:
    """Render a terminal title with the active Git context included."""
    raw_prompt = prompt.strip()
    normalized_prompt = normalize_task_description(raw_prompt) or ""
    display_prompt = normalized_prompt or raw_prompt[:40]
    if not raw_prompt:
        return project_git_context(project_path or "")
    context = project_git_context(project_path or "")
    max_title_length = 255
    if len(context) >= max_title_length - 4:
        return f"{context[:max_title_length - 3].rstrip()}..."

    available_prompt_chars = max(0, max_title_length - 4 - len(context))
    shortened_prompt = display_prompt[:available_prompt_chars].rstrip() + (
        "..." if len(display_prompt) > available_prompt_chars else ""
    )
    return f"{shortened_prompt} · {context}"


def completion_message_for_project(project_name: str) -> str:
    """Build a spoken completion message for code-commit launches."""
    project_label = project_name or "Agent Command Center"
    return COMMIT_TTS_MESSAGE_TEMPLATE.format(project_name=project_label)


def test_run_message_for_project(project_name: str) -> str:
    """Build a spoken announcement for a test-suite run.

    Args:
        project_name: Human-readable project name; falls back to the repo's
            default label when empty so the announcement is never blank.

    Returns:
        The spoken text, e.g. ``"Agent command center test"``.
    """
    project_label = project_name or "Agent Command Center"
    return TEST_TTS_MESSAGE_TEMPLATE.format(project_name=project_label)
