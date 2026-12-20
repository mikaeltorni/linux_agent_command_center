"""Focused sibling module of kitty_outline.py (kitty_outline_notes).
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, TextIO




def outline_notes_from_status_entries(
    entries: Sequence[Mapping[str, Any]],
) -> list[OutlineNoteInput]:
    """Build outline inputs from ACC-published agent status entries.

    Uses each entry's stable outline id (note id when present, otherwise the
    tmux session name). Optional ``project_color`` RGB lists are honored when
    phase is later absent; with a phase present, phase colors win.

    Args:
        entries: Published agent status dicts with at least ``note_id`` or
            ``tmux_name``, and optional ``project_color`` as ``[r,g,b]``.

    Returns:
        One :class:`OutlineNoteInput` per outlineable entry.
    """
    results: list[OutlineNoteInput] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        note_id = str(entry.get("note_id") or "").strip()
        tmux_name = str(entry.get("tmux_name") or "").strip()
        outline_id = note_id or tmux_name
        if not outline_id:
            continue
        project_color: tuple[int, int, int] | None = None
        raw = entry.get("project_color")
        if (
            isinstance(raw, (tuple, list))
            and len(raw) == 3
            and all(isinstance(channel, int) for channel in raw)
        ):
            project_color = (int(raw[0]), int(raw[1]), int(raw[2]))
        results.append(
            OutlineNoteInput(note_id=outline_id, project_color=project_color)
        )
    return results
