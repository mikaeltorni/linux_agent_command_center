"""scripts/agent_phase_resolve.py — goal slice.
"""
from __future__ import annotations


import re




# Claude Code's session-goal status line, e.g. "◎ /goal active (19m)", painted
# right-aligned while a session-scoped goal hook is armed. Mirrors
# ``phrase_automation``'s ``agent_monitor.stale_pane._GOAL_STATUS_LINE_RE`` so
# both surfaces agree on when a run is goal-driven. Anchoring on the glyph plus
# the parenthesised age keeps prose that merely mentions ``/goal`` — a prompt,
# a transcript line, this very comment — from counting.
_GOAL_STATUS_LINE_RE = re.compile(
    r"^[^\S\n]*◎[^\S\n]*/goal[^\S\n]+active[^\S\n]*\(",
    re.MULTILINE,
)


def pane_has_active_goal(pane_text: str) -> bool:
    """Return whether the pane shows the ``/goal`` Stop-hook status line.

    Args:
        pane_text: Live pane capture for the terminal's session.

    Returns:
        ``True`` when a goal is currently being pursued in that pane.
    """
    if not pane_text:
        return False
    return bool(_GOAL_STATUS_LINE_RE.search(pane_text))
