"""Focused sibling module of kitty_outline.py (kitty_outline_specs).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, TextIO




@dataclass(frozen=True)
class OutlineNoteInput:
    """One In Progress note fed into the outline sync planner.

    Attributes:
        note_id: Stable in-progress note id.
        project_color: Primary project RGB when the note has a project tag;
            ``None`` falls back to the phase badge color.
    """

    note_id: str
    project_color: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class KittyOutlineTarget:
    """One remote-control destination for a note-linked Kitty window.

    Attributes:
        note_id: In-progress note id this target belongs to.
        listen_on: Kitty ``--to`` address (per-process abstract socket).
        window_id: Kitty window id for ``--match id:…`` (preferred).
        platform_window_id: X11 window id for the OS frame (GTK helper).
        kitty_pid: Outer Kitty process id (xdotool fallback).
    """

    note_id: str
    listen_on: str
    window_id: str
    platform_window_id: int = 0
    kitty_pid: int = 0


@dataclass(frozen=True)
class OutlineSpec:
    """Description of an edge-outline apply or clear for one note/window.

    Attributes:
        note_id: In-progress note id used for kitty ``env:`` matching.
        color: Resolved outline color, or ``None`` when clearing.
        action: ``"apply"``, ``"clear"``, or ``"hide"``. ``hide`` clears
            Kitty's native border color while retaining its spacing.
        opacity: Target opacity (informative; encoded into color CSS on apply).
        edge_only: Always True — outline is borders/margin only.
        changes_geometry: Always False — never resize/move the OS window.
        margin: Internal margin used so borders draw (apply/hide only).
    """

    note_id: str
    color: OutlineColor | None
    action: str
    opacity: float = OUTLINE_OPACITY
    edge_only: bool = True
    changes_geometry: bool = False
    margin: int = OUTLINE_MARGIN

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly snapshot for tests and diagnostics."""
        payload: dict[str, Any] = {
            "note_id": self.note_id,
            "action": self.action,
            "opacity": self.opacity,
            "edge_only": self.edge_only,
            "changes_geometry": self.changes_geometry,
            "margin": self.margin,
        }
        if self.color is not None:
            payload["color"] = {
                "rgb": list(self.color.rgb),
                "hex_rgb": self.color.hex_rgb,
                "css_hex": self.color.css_hex,
                "source": self.color.source,
                "opacity": self.color.opacity,
            }
        return payload


@dataclass(frozen=True)
class OutlineCommand:
    """One injectable kitty remote-control argv list.

    Attributes:
        argv: Full command including ``kitty`` binary path or name.
        action: ``apply_colors`` / ``apply_margin`` / ``clear_colors`` /
            ``clear_margin``.
        changes_geometry: Always False for this feature.
    """

    argv: list[str]
    action: str
    changes_geometry: bool = False


@dataclass(frozen=True)
class OutlineSyncPlan:
    """Diff between desired and currently applied outline fingerprints.

    Attributes:
        to_apply: note_id → color that must be (re)applied.
        to_clear: note_ids whose outline must be removed.
    """

    to_apply: dict[str, OutlineColor]
    to_clear: list[str]
