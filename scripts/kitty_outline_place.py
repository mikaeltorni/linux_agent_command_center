"""Focused sibling module of kitty_outline.py (kitty_outline_place).
"""
from __future__ import annotations

from dataclasses import dataclass, replace




@dataclass(frozen=True)
class OutlinePlaceKey:
    """Last successfully applied outline strip appearance for one host.

    Used by :func:`outline_place_needed` so the geometry poll can skip
    reparent / MoveResize / Clear / Map / Raise when nothing visible changed.
    The bottom strip sits on the same edge as the tmux status bar; clearing it
    every poll tick is what makes a stable green DONE outline flash.

    Attributes:
        frame: Root-coordinate ``(x, y, width, height)`` of the terminal box.
        rgb: Strip color channels 0–255.
        opacity: Strip opacity in ``0..1``.
        thickness: Strip thickness in pixels.
        parent: Frame-window id strips are reparented into, or ``None`` when
            left as root children.
    """

    frame: tuple[int, int, int, int]
    rgb: tuple[int, int, int]
    opacity: float
    thickness: int
    parent: int | None = None


def outline_place_needed(
    last: OutlinePlaceKey | None,
    desired: OutlinePlaceKey,
    *,
    geometry_threshold_px: int = 1,
) -> bool:
    """Return True when outline strips must be re-placed on X11.

    Pure decision helper for the outline helper's place/poll path. Skips
    redraw when geometry (within ``geometry_threshold_px``), color, opacity,
    thickness, and parent all match the last successful place. Always
    returns True for the first show (``last is None``).

    Args:
        last: Previously applied place key, or ``None`` before first place
            / after hide.
        desired: Desired place key for this tick.
        geometry_threshold_px: Min absolute pixel delta on any frame axis
            that counts as a geometry change (default 1 = any pixel).

    Returns:
        True when X11 place must run; False when the tick is a no-op.
    """
    if last is None:
        return True
    if tuple(last.rgb) != tuple(desired.rgb):
        return True
    if int(last.thickness) != int(desired.thickness):
        return True
    if last.parent != desired.parent:
        return True
    if abs(float(last.opacity) - float(desired.opacity)) > 1e-3:
        return True
    # Treat sub-threshold jitter as unchanged; any real move re-places.
    if geometry_delta_large(
        last.frame,
        desired.frame,
        threshold_px=max(1, int(geometry_threshold_px)),
    ):
        return True
    return False


def opacity_is_visibly_present(opacity: float) -> bool:
    """Return True when opacity is high enough to read on dark terminals."""
    return float(opacity) >= MIN_VISIBLE_OPACITY


# EWMH: window is sticky / on all virtual desktops.
ALL_DESKTOPS = 0xFFFFFFFF


def outline_visible_on_workspace(
    window_desktop: int | None,
    current_desktop: int | None,
) -> bool:
    """Return whether outline strips should be mapped for a terminal.

    Override-redirect outline windows ignore the window manager's workspace
    stacking, so they would otherwise stay visible on every desktop. Callers
    must unmap strips when this returns False.

    Args:
        window_desktop: 0-based desktop of the linked Kitty OS window, or
            ``None`` when unknown. ``0xFFFFFFFF`` means sticky / all desktops.
        current_desktop: 0-based currently viewed desktop, or ``None``.

    Returns:
        True when strips should be shown; False when they must be hidden.
        When either side is unknown, defaults to True (degraded show) so a
        missing xdotool never blanks all outlines.
    """
    if window_desktop is None or current_desktop is None:
        return True
    if int(window_desktop) == ALL_DESKTOPS:
        return True
    return int(window_desktop) == int(current_desktop)
