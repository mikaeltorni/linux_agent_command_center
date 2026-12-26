"""Project names, task text and terminal titles, answered by the native library."""

from __future__ import annotations

import sys

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)


def _ask(action: str, **fields: str | None) -> str:
    """Ask the native library one project question.

    Parameters: action - question name; fields - its text values, where None means empty.
    Returns: the answer.
    """
    print(f"action={action} fields={sorted(fields)}", file=sys.stderr)
    values = {name: str(value or "") for name, value in fields.items()}
    result = acc_native.call(logger, "project", action=action, **values)
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def default_project_root(path: str | None = "") -> str:
    """Find the primary checkout, so that work resumes there and not in an old worktree.

    Parameters: path - folder in any worktree; empty for the working directory.
    Returns: the primary checkout, or the resolved folder outside Git.
    """
    print(f"path={path}", file=sys.stderr)
    result = _ask("root", path=path)
    print(result, file=sys.stderr)
    return result


def human_project_name(path: str) -> str:
    """Turn a project path into words.

    Parameters: path - project path or name.
    Returns: the capitalized name, or "Project".
    """
    print(f"path={path}", file=sys.stderr)
    result = _ask("name", path=path)
    print(result, file=sys.stderr)
    return result


def clean_title_prompt(prompt: str | None) -> str:
    """Prepare a prompt for display.

    Parameters: prompt - prompt as typed; other types count as empty.
    Returns: one line without the `RAW:` and `/goal` markers.
    """
    print(f"prompt=<{type(prompt).__name__}>", file=sys.stderr)
    result = _ask("clean", text=prompt if isinstance(prompt, str) else "")
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def task_description_from_command(command: str) -> str:
    """Read the task from a launch command.

    Parameters: command - command text.
    Returns: the prompt after a known agent name, or the whole command.
    """
    print(f"command=<{len(command)} characters>", file=sys.stderr)
    result = _ask("command_task", command=command)
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def window_title_description(prompt: str) -> str:
    """Describe a task in a title.

    Parameters: prompt - prompt as typed.
    Returns: the short description, or "Agent".
    """
    print(f"prompt=<{len(prompt or '')} characters>", file=sys.stderr)
    result = _ask("description", text=prompt)
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def build_window_title(
    prompt: str, project_path: str | None = "", worktree_path: str | None = None
) -> str:
    """Build a window title from the task and its worktree.

    Parameters: prompt - prompt as typed; project_path - project folder;
        worktree_path - worktree folder, preferred when set.
    Returns: the title. A primary checkout is shown as "no worktree".
    """
    print(f"project_path={project_path} worktree_path={worktree_path}", file=sys.stderr)
    result = _ask("window_title", text=prompt, project=project_path, worktree=worktree_path)
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def prompt_title_with_git_context(prompt: str, project_path: str | None = "") -> str:
    """Build a terminal title from a prompt, the project and its branch.

    Parameters: prompt - prompt as typed; project_path - project folder.
    Returns: the title, cut to fit a terminal.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    result = _ask("prompt_title", text=prompt, project=project_path)
    print(f"result=<{len(result)} characters>", file=sys.stderr)
    return result


def completion_message_for_project(project_name: str) -> str:
    """Say that a commit launched by code finished.

    Parameters: project_name - spoken project name; empty for this repository.
    Returns: the spoken text.
    """
    print(f"project_name={project_name}", file=sys.stderr)
    result = f"{project_name or 'Agent Command Center'} commit complete"
    print(result, file=sys.stderr)
    return result
