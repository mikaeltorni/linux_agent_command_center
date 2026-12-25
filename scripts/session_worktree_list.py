"""scripts/session_worktree.py — list slice.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from acc_logging_utils import log_call


def repository_name_for_worktree(root: str) -> str:
    """Return the owning repository basename for a linked worktree path.

    Reads the ``.git`` gitdir pointer so a sibling-repo worktree still names
    its owner checkout without spawning ``git``.

    Args:
        root: Absolute linked-worktree directory.

    Returns:
        The repository directory name, or the worktree basename when the
        gitdir pointer cannot be parsed.
    """
    candidate = Path(root).expanduser()
    marker = candidate / ".git"
    if marker.is_file():
        try:
            marker_text = marker.read_text(encoding="utf-8").strip()
        except OSError:
            return candidate.name
        if marker_text.startswith("gitdir:"):
            gitdir_text = marker_text.removeprefix("gitdir:").strip()
            gitdir = Path(gitdir_text)
            if not gitdir.is_absolute():
                gitdir = marker.parent / gitdir
            if gitdir.parent.name == "worktrees":
                return gitdir.parent.parent.parent.name
    return candidate.name


@log_call(logger)
def format_linked_worktree_list(roots: Iterable[str]) -> str:
    """Format each linked worktree as ``repo  worktree  path``.

    Args:
        roots: Absolute linked-worktree directories. Invalid paths are skipped
            so a one-worktree or empty input cannot invent extra rows.

    Returns:
        Newline-joined rows, or ``""`` when nothing is a live linked worktree.
    """
    lines: list[str] = []
    for raw in roots:
        root = linked_worktree_root(raw)
        if not root:
            continue
        repo = repository_name_for_worktree(root)
        name = Path(root).name
        lines.append(f"{repo}  {name}  {root}")
    return "\n".join(lines)


@log_call(logger)
def session_worktree_list_text(
    kind: str, session_id: str, project_path: str, codex_home: str = ""
) -> str:
    """Return the display list of linked worktrees for one session.

    Args:
        kind: ACC agent kind.
        session_id: Runtime session id recorded for the ACC launch.
        project_path: Original repository root recorded for the ACC launch.
        codex_home: Codex home for codex-style kinds.

    Returns:
        The :func:`format_linked_worktree_list` text for that session.
    """
    roots = linked_worktrees_for_kind(kind, session_id, project_path, codex_home)
    logger.info(
        "session worktree list kind=%s id=%s count=%s",
        kind,
        session_id,
        len(roots),
    )
    return format_linked_worktree_list(roots)
