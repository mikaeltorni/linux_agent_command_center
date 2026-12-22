"""Focused sibling module of kitty_outline.py (kitty_outline_frame).
"""
from __future__ import annotations

import os
from collections.abc import Callable, Collection, Mapping, Sequence




def resolve_toplevel_ancestor(
    window: int,
    root: int,
    parent_of: Callable[[int], int | None],
    *,
    max_depth: int = 32,
) -> int | None:
    """Walk up the X11 parent chain to the top-level (child-of-root) window.

    Outline strips must be stacked directly *above* the terminal's WM frame —
    not raised to the global top — so windows covering the terminal also cover
    its outline. Under a reparenting WM (Mutter) the kitty client is wrapped in
    a frame window whose parent is the root; that frame is the valid restack
    sibling for root-level override-redirect strips.

    Args:
        window: Starting X11 window id (the kitty client window).
        root: Root window id of the screen.
        parent_of: Lookup returning the parent id of a window, or ``None`` /
            ``0`` when the query fails.
        max_depth: Cycle/pathology guard on the walk length.

    Returns:
        The ancestor whose parent is ``root`` (``window`` itself when it is a
        direct root child), or ``None`` when the chain cannot be resolved.
    """
    current = int(window)
    if current == 0 or current == int(root):
        return None
    for _ in range(max(1, int(max_depth))):
        parent = parent_of(current)
        if not parent:
            return None
        if int(parent) == int(root):
            return current
        current = int(parent)
    return None


def build_frame_upsert_line(
    note_id: str,
    x11_window_id: int,
    color: OutlineColor,
    *,
    thickness: int = OUTLINE_THICKNESS,
) -> str:
    """Build one helper protocol UPSERT line for a note-linked OS window.

    Args:
        note_id: Stable in-progress note id.
        x11_window_id: Decimal X11 window id (kitty ``platform_window_id``).
        color: Resolved outline color.
        thickness: Edge strip thickness in pixels.

    Returns:
        A single protocol line without a trailing newline.
    """
    r, g, b = color.rgb
    return (
        f"UPSERT {note_id} {int(x11_window_id)} {r} {g} {b} "
        f"{float(color.opacity):.3f} {int(thickness)}"
        + (f" {color.completion_id}" if color.completion_id else "")
    )


def build_frame_remove_line(note_id: str) -> str:
    """Build one helper protocol REMOVE line."""
    return f"REMOVE {(note_id or '').strip()}"


# Width reserved at a terminal frame's top-right corner for the window-manager
# controls (minimize, maximize, close). Mutter paints those three buttons in a
# 37 px titlebar on this desktop; 132 px clears the whole control cluster plus a
# visible gap, so a right-aligned label never sits under a button the user is
# about to click. Override with ``ACC_OUTLINE_BUTTON_ZONE_PX`` for a theme whose
# controls are wider (or narrower).
TITLEBAR_BUTTON_ZONE_PX = 132


def titlebar_button_zone_px(environ: Mapping[str, str] | None = None) -> int:
    """Return the reserved top-right width for the window controls.

    Args:
        environ: Environment mapping to read ``ACC_OUTLINE_BUTTON_ZONE_PX``
            from; defaults to the process environment.

    Returns:
        The configured non-negative reserve, or
        :data:`TITLEBAR_BUTTON_ZONE_PX` when unset or unparsable.
    """
    source = os.environ if environ is None else environ
    raw = str(source.get("ACC_OUTLINE_BUTTON_ZONE_PX", "")).strip()
    if not raw:
        return TITLEBAR_BUTTON_ZONE_PX
    try:
        return max(0, int(raw))
    except ValueError:
        return TITLEBAR_BUTTON_ZONE_PX
