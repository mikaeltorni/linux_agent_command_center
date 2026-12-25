"""scripts/session_worktree.py — linked slice.
"""
from __future__ import annotations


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
