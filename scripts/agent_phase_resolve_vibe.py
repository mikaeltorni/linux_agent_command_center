"""scripts/agent_phase_resolve.py — vibe slice.
"""
from __future__ import annotations


import re




# Vibe reserves the bottom row for the project and optional usage/context.
# Its composer sits between two rules, the top one labelled with the model
# and approval mode, or just the approval mode in a narrow pane.
_VIBE_COMPACT_APPROVAL_LABELS = ("accept edits", "auto approve", "smart approve", "ask", "custom")
_VIBE_COMPOSER_HEADER_RE = re.compile(
    r"─+ (?:.+ · [^─]+|" + "|".join(_VIBE_COMPACT_APPROVAL_LABELS) + r") ─+"
)
_VIBE_COMPOSER_BOTTOM_RE = re.compile(r"(?:─+|(?:─+ )?(?:\S+ )?navigate ─+)")
_VIBE_INPUT_START_RE = re.compile(r"^(?:>(?: |$)|[/!])")
_VIBE_SUGGESTION_TOP_RE = re.compile(r"┌─+┐")
_VIBE_SUGGESTION_BOTTOM_RE = re.compile(r"└─+┘")


def _vibe_composer_region(lines: list[str]) -> tuple[int, int, int] | None:
    """Locate Vibe's live input between the native rules at the end of the screen.

    Parameters: lines - visible pane rows, including leading indentation.
    Returns: start of editor chrome, first input row, and exclusive input end,
        or None if the capture has no native Vibe composer.
    """
    print(f"lines={object.__repr__(lines)}")
    status = len(lines) - 1
    while status >= 0 and not lines[status].strip():
        status -= 1
    end = status - 1
    if end < 2 or not _VIBE_COMPOSER_BOTTOM_RE.fullmatch(lines[end].rstrip()):
        print(None)
        return None
    start = end - 1
    while start > 0 and (not lines[start].strip() or lines[start].startswith("  ")):
        start -= 1
    chrome = start - 1
    if chrome < 0 or not _VIBE_INPUT_START_RE.match(lines[start]):
        print(None)
        return None
    header = lines[chrome].rstrip()
    compact_label = header.strip()
    compact = header.startswith(" ") and len(compact_label) >= 3 and any(
        label.startswith(compact_label) for label in _VIBE_COMPACT_APPROVAL_LABELS
    )
    if not compact and not _VIBE_COMPOSER_HEADER_RE.fullmatch(header):
        print(None)
        return None
    # Slash and mention suggestions appear directly above the editor and can
    # change with each key. Leave ordinary boxes in the conversation intact.
    if lines[start].removeprefix("> ").lstrip().startswith(("/", "@")):
        menu_bottom = chrome - 1
        if menu_bottom >= 0 and _VIBE_SUGGESTION_BOTTOM_RE.fullmatch(lines[menu_bottom].rstrip()):
            menu_top = menu_bottom - 1
            while menu_top >= 0 and lines[menu_top].startswith("│"):
                menu_top -= 1
            if menu_top >= 0 and _VIBE_SUGGESTION_TOP_RE.fullmatch(lines[menu_top].rstrip()):
                chrome = menu_top
    result = (chrome, start, end)
    print(result)
    return result
