"""scripts/agent_phase_resolve.py — goal slice.
"""
from __future__ import annotations


import re
import sys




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
# With a custom statusline, Claude paints the glyph at the end of that row
# instead. Only the footer below the input box's closing rule may match, so
# transcript and draft copies of such a row do not count.
_INPUT_BOX_RULE_RE = re.compile(r"^[^\S\n]*─{10,}[^\S\n]*$", re.MULTILINE)
_SHARED_GOAL_STATUS_RE = re.compile(r"[^\S\n]◎[^\S\n]*/goal[^\S\n]+active[^\S\n]*\(")


def pane_has_active_goal(pane_text: str) -> bool:
    """Return whether the pane shows the ``/goal`` Stop-hook status.

    Parameters: pane_text - live pane capture for the terminal's session.
    Returns: True when a goal is currently being pursued in that pane.
    """
    print(f"pane_text=<{len(pane_text or '')} chars>", file=sys.stderr)
    active = bool(pane_text and _GOAL_STATUS_LINE_RE.search(pane_text))
    if pane_text and not active:
        rules = list(_INPUT_BOX_RULE_RE.finditer(pane_text))
        active = bool(rules and _SHARED_GOAL_STATUS_RE.search(pane_text, rules[-1].end()))
    print(active, file=sys.stderr)
    return active
