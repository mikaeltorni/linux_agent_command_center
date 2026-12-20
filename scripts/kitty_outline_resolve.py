"""Focused sibling module of kitty_outline.py (kitty_outline_resolve).
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, TextIO




def resolve_outline_color(
    project_color: tuple[int, int, int] | None,
    phase: str | None,
    *,
    rate_limited: bool = False,
    focused: bool = False,
) -> OutlineColor:
    """Resolve phase, provider quota and focus cues for one terminal outline.

    Interruption red takes precedence over selection and account cues until
    native resumed work clears the interruption. Other phases retain focus
    teal, followed by provider RATE pink, then phase or project color.

    Parameters: project_color - optional project RGB; phase - lifecycle phase;
        rate_limited - provider exhausted; focused - terminal owns focus.
    Returns: resolved outline identity with the shared opacity.
    """
    print(f"project_color={project_color} phase={phase} rate_limited={rate_limited} focused={focused}")
    phase_key = (phase or "").strip().upper()
    source = "phase"
    if phase_key == "INTERRUPTED":
        hex_color = AGENT_PHASE_BADGE_COLORS[phase_key]
    elif focused:
        hex_color = FOCUSED_OUTLINE_HEX
        source = "focused"
    elif rate_limited:
        hex_color = RATE_LIMIT_OUTLINE_HEX
        source = "rate-limit"
    elif phase_key:
        hex_color = AGENT_PHASE_BADGE_COLORS.get(phase_key, AGENT_PHASE_BADGE_COLORS["UNKNOWN"])
    elif project_color is not None:
        rgb = tuple(max(0, min(255, int(channel))) for channel in project_color)
        result = OutlineColor(rgb=rgb, opacity=OUTLINE_OPACITY, source="project")
        print(result)
        return result
    else:
        hex_color = AGENT_PHASE_BADGE_COLORS["UNKNOWN"]
    rgb = tuple(bytes.fromhex(hex_color))
    result = OutlineColor(rgb=rgb, opacity=OUTLINE_OPACITY, source=source)
    print(result)
    return result


def rate_limited_outline_ids(banners: Mapping[str, Any] | None) -> set[str]:
    """Select provider-wide pink borders using the shared banner decision.

    Parameters: banners - optional mapping of outline ids to banner objects or mappings.
    Returns: outline ids to paint with the rate-limit border.
    """
    print(f"banners={object.__repr__(banners)}")
    limited: set[str] = set()
    for outline_id, banner in (banners or {}).items():
        key = (outline_id or "").strip()
        if not key:
            continue
        if isinstance(banner, Mapping):
            flag = banner.get("limited", False)
        else:
            flag = getattr(banner, "limited", False)
        if bool(flag):
            limited.add(key)
    print(limited)
    return limited


def frame_geometry_from_parent(
    parent_abs_x: int,
    parent_abs_y: int,
    parent_width: int,
    parent_height: int,
) -> tuple[int, int, int, int]:
    """Return the WM reparent parent box (includes CSD shadows — avoid for outlines).

    Kept for diagnostics/tests. Live outlines use
    :func:`frame_geometry_from_client_and_extents` so Super+T borders hug the
    visible window, not the drop-shadow bounding box.

    Args:
        parent_abs_x: Parent Absolute upper-left X.
        parent_abs_y: Parent Absolute upper-left Y.
        parent_width: Parent Width.
        parent_height: Parent Height.

    Returns:
        Parent box in root coordinates (shadow-inflated on Mutter).
    """
    return (
        int(parent_abs_x),
        int(parent_abs_y),
        max(1, int(parent_width)),
        max(1, int(parent_height)),
    )


def frame_geometry_from_xwininfo(
    *,
    absolute_x: int,
    absolute_y: int,
    relative_x: int,
    relative_y: int,
    width: int,
    height: int,
    right_extent: int | None = None,
    bottom_extent: int | None = None,
) -> tuple[int, int, int, int]:
    """Build outer frame ``(x, y, w, h)`` from *client* xwininfo fields.

    On this WM, Absolute is the **client** root position (not the frame).
    Relative is the client offset inside the frame, so::

        frame_origin = (absolute - relative)
        frame_size   = client_size + left + right / top + bottom

    Left/top extents equal Relative X/Y. Right/bottom must be supplied when
    known (from the parent frame or ``_NET_FRAME_EXTENTS``); when omitted,
    right defaults to left (``relative_x``) and bottom defaults to 0 so we
    never invent a fake bottom chrome.

    Args:
        absolute_x: Client Absolute upper-left X.
        absolute_y: Client Absolute upper-left Y.
        relative_x: Client Relative upper-left X (left chrome).
        relative_y: Client Relative upper-left Y (top chrome).
        width: Client width.
        height: Client height.
        right_extent: Optional right chrome width (defaults to ``relative_x``).
        bottom_extent: Optional bottom chrome height (defaults to 0).

    Returns:
        Outer frame box in root coordinates.
    """
    ax = int(absolute_x)
    ay = int(absolute_y)
    rx = max(0, int(relative_x))
    ry = max(0, int(relative_y))
    right = rx if right_extent is None else max(0, int(right_extent))
    bottom = 0 if bottom_extent is None else max(0, int(bottom_extent))
    return (
        ax - rx,
        ay - ry,
        max(1, int(width) + rx + right),
        max(1, int(height) + ry + bottom),
    )


def frame_geometry_from_client_and_extents(
    client_x: int,
    client_y: int,
    client_w: int,
    client_h: int,
    *,
    left: int = 0,
    right: int = 0,
    top: int = 0,
    bottom: int = 0,
) -> tuple[int, int, int, int]:
    """Expand client geometry by ``_NET_FRAME_EXTENTS`` (left,right,top,bottom)."""
    l = max(0, int(left))
    r = max(0, int(right))
    t = max(0, int(top))
    b = max(0, int(bottom))
    return (
        int(client_x) - l,
        int(client_y) - t,
        max(1, int(client_w) + l + r),
        max(1, int(client_h) + t + b),
    )


def outline_poll_seconds(max_refresh_hz: float) -> float:
    """Return the geometry poll interval for the highest connected refresh rate.

    Args:
        max_refresh_hz: Peak active monitor rate (e.g. 119.98). Clamped to a
            practical 30–144 Hz band so X11 isn't flooded on bogus values.

    Returns:
        Seconds between geometry polls (``1 / hz``).
    """
    hz = float(max_refresh_hz)
    if hz <= 0 or hz != hz:  # noqa: PLR0124 — NaN check
        hz = 60.0
    hz = max(30.0, min(hz, 144.0))
    return 1.0 / hz


# Floor for ``select`` when the poll interval has already elapsed: keep the
# loop responsive without spinning. Must stay well below outline_poll_seconds
# at 144 Hz (~6.9 ms) so it never becomes the effective poll rate.
OUTLINE_SELECT_MIN_TIMEOUT = 0.001


def outline_select_timeout(
    poll_seconds: float,
    elapsed_since_poll: float,
    *,
    min_timeout: float = OUTLINE_SELECT_MIN_TIMEOUT,
) -> float:
    """Return the ``select`` wait for one outline-helper loop iteration.

    Must never clamp to a large fixed floor (e.g. 50 ms) that overrides a
    monitor-matched ``poll_seconds`` (~8 ms at 120 Hz).

    Args:
        poll_seconds: Target geometry poll interval from
            :func:`outline_poll_seconds`.
        elapsed_since_poll: Seconds since the last geometry poll.
        min_timeout: Tiny positive floor when the next poll is due immediately
            (avoids a busy-spin ``select`` with timeout 0 in a tight loop).

    Returns:
        Seconds to pass to ``select.select``; always ``<= poll_seconds`` when
        ``elapsed_since_poll >= 0`` and ``poll_seconds > 0``.
    """
    poll = max(0.0, float(poll_seconds))
    if poll <= 0.0:
        return max(0.0, float(min_timeout))
    remaining = poll - max(0.0, float(elapsed_since_poll))
    if remaining <= 0.0:
        return max(0.0, min(float(min_timeout), poll))
    return remaining
