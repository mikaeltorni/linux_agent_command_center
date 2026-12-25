"""scripts/session_worktree.py — list slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call
from scan_pass import once_per_pass




@once_per_pass(lambda kind, session_id, project_path, codex_home="": (kind, session_id, project_path, codex_home))
@log_call(logger)
def linked_worktrees_for_kind(
    kind: str, session_id: str, project_path: str, codex_home: str = ""
) -> list[str]:
    """Return every live linked worktree supported by a session's tool evidence.

    The latest-worktree resolver performs the transcript scan and owns its
    provider-specific validation. This view shares that scan and also includes
    a linked worktree used as the launch directory.

    Parameters: kind - ACC agent kind (codex, claude, grok, vibe, antigravity, ...);
        session_id - runtime session id recorded for the ACC launch;
        project_path - original repository root recorded for the ACC launch;
        codex_home - Codex or Vibe home override, unused for other kinds.
    Returns: sorted absolute linked-worktree roots, empty when the session never
        left a main checkout.
    """
    print(
        f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}",
        file=sys.stderr,
    )
    normalized = (kind or "").strip().lower()
    latest_worktree_for_kind(normalized, session_id, project_path, codex_home)
    project = _resolved_project_path(project_path)
    cache_kind = normalized if normalized in _PROVIDER_TRANSCRIPT_KINDS else "codex"
    key = _session_cache_key(
        cache_kind,
        session_id,
        project,
        _provider_home_for_kind(normalized, codex_home),
    )
    roots = {root for root in _SESSION_ALL_WORKTREES.get(key, ()) if linked_worktree_root(root)}
    launch_root = linked_worktree_root(project)
    if launch_root:
        roots.add(launch_root)
    result = sorted(roots)
    print(result, file=sys.stderr)
    return result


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


def _scan_tail_only(key: tuple[str, str, str, str]) -> bool:
    """Mark ``key`` scanned and report whether only appended tails are needed."""
    if key in _SCANNED_SESSIONS:
        return True
    _SCANNED_SESSIONS.add(key)
    return False
