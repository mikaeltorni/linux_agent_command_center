"""test_kitty_outline checks: commands scenarios (split from tests/test_kitty_outline.py)."""

from __future__ import annotations
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from kitty_outline import KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, outline_notes_from_status_entries


def test_outline_notes_from_status_entries_prefers_note_id():
    notes = outline_notes_from_status_entries(
        [
            {"note_id": "n1", "tmux_name": "acc-codex-x", "project_color": [1, 2, 3]},
            {"note_id": "", "tmux_name": "acc-grok-y"},
            {"note_id": "", "tmux_name": ""},
        ]
    )
    assert [n.note_id for n in notes] == ["n1", "acc-grok-y"]
    assert notes[0].project_color == (1, 2, 3)
