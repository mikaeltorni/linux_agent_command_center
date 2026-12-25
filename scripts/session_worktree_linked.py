"""scripts/session_worktree.py — linked slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterable

from scan_pass import once_per_pass




@once_per_pass(str)
def linked_worktree_root(path: str | Path) -> str:
    """Return the linked Git worktree root containing ``path``, or ``""``.

    Unlike launch-repository-only validation, this deliberately accepts a
    linked worktree owned by a sibling repository. Setup-family routing often
    starts an agent from one project and moves implementation into the actual
    owner repository. Primary checkouts are rejected: standard Git linked
    worktrees have a ``.git`` file pointing into the common repository.

    Args:
        path: Absolute candidate directory or a file/directory beneath it.

    Returns:
        The resolved linked-worktree root, or an empty string for main
        checkouts, missing paths, unreadable paths, and non-Git paths.
    """
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        return ""
    # Tool inputs often name a file that does not exist yet. Walk to the first
    # existing directory, then locate the nearest Git marker without spawning
    # one ``git`` process per repeated transcript path.
    while not _path_is_dir(candidate) and candidate != candidate.parent:
        candidate = candidate.parent
    return _directory_worktree(candidate)


@once_per_pass(str)
def _directory_worktree(directory: Path) -> str:
    """Return the linked worktree root at or above an existing directory.

    Parameters: directory - absolute directory; its parents are looked up
        through this function, so one pass reads each marker once.
    Returns: resolved linked root, or "" for a primary checkout, submodule or
        a path outside Git.
    """
    print(f"directory={directory}", file=sys.stderr)
    marker = directory / ".git"
    kind = _git_marker_kind(marker)
    result = None
    if kind == "dir":
        result = ""
    elif kind == "file":
        try:
            result = _marker_worktree(marker)
        except OSError as exc:
            logger.debug("linked worktree marker failed path=%s: %s", marker, exc)
    if result is None:
        result = "" if directory == directory.parent else _directory_worktree(directory.parent)
    print(result, file=sys.stderr)
    return result


def _marker_worktree(marker: Path) -> str:
    """Validate a ``.git`` file as the marker of a linked worktree.

    A linked worktree points directly to ``.git/worktrees/<name>``. Submodules
    also use ``.git`` files, but point below ``modules`` and must not become
    the session's outer worktree title.

    Parameters: marker - existing ``.git`` file.
    Returns: resolved worktree root, or "" for any other kind of checkout.
    """
    print(f"marker={marker}", file=sys.stderr)
    text = marker.read_text(encoding="utf-8").strip()
    gitdir = Path(text.removeprefix("gitdir:").strip())
    if not gitdir.is_absolute():
        gitdir = marker.parent / gitdir
    linked = text.startswith("gitdir:") and gitdir.parent.name == "worktrees" and _path_is_dir(gitdir)
    result = str(marker.parent.resolve()) if linked else ""
    print(result, file=sys.stderr)
    return result


def _session_cache_key(
    kind: str, session_id: str, project_path: str, provider_home: str
) -> tuple[str, str, str, str]:
    """Return the in-process cache key for one provider transcript."""
    return (
        (kind or "").strip().lower(),
        (session_id or "").strip(),
        str(Path(project_path).expanduser()),
        str(Path(provider_home).expanduser()) if provider_home else "",
    )


def _cached_worktree(key: tuple[str, str, str, str]) -> str:
    """Return a still-valid cached linked worktree for ``key``."""
    cached = _SESSION_WORKTREES.get(key, "")
    if cached and linked_worktree_root(cached):
        return cached
    _SESSION_WORKTREES.pop(key, None)
    return ""


def _remember_worktree(
    key: tuple[str, str, str, str], root: str, *, source: str
) -> str:
    """Cache ``root`` and log only genuine worktree-selection transitions."""
    previous = _SESSION_WORKTREES.get(key, "")
    _SESSION_WORKTREES[key] = root
    if previous != root:
        logger.info(
            "session worktree selected kind=%s id=%s source=%s root=%s",
            key[0],
            key[1],
            source,
            root,
        )
    return root


def _remember_all_worktrees(key: tuple[str, str, str, str], roots: Iterable[str]) -> None:
    """Retain validated tool targets across bounded transcript tail scans."""
    known = _SESSION_ALL_WORKTREES.setdefault(key, set())
    before = len(known)
    known.update(root for root in roots if linked_worktree_root(root))
    if len(known) != before:
        logger.info("session worktree set changed kind=%s id=%s count=%s", key[0], key[1], len(known))


def worktree_count_mark(count: int) -> str:
    """Return the session mark ``·N`` when at least two linked worktrees exist.

    Args:
        count: Distinct live linked-worktree roots for one session.

    Returns:
        ``·N`` with no space between the center dot and the integer when
        ``count >= 2``, otherwise an empty string.
    """
    if count < 2:
        return ""
    return f"·{count}"


def with_worktree_count_mark(text: str, count: int) -> str:
    """Append `` ·N`` to ``text`` when ``count`` is at least two.

    Args:
        text: Existing title or worktree identity.
        count: Distinct live linked-worktree roots for one session.

    Returns:
        ``text`` unchanged when there are fewer than two worktrees, otherwise
        ``text`` plus a space and :func:`worktree_count_mark`.
    """
    mark = worktree_count_mark(count)
    if not mark:
        return text
    return f"{text} {mark}"
