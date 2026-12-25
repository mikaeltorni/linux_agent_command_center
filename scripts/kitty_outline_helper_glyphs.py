"""kitty_outline_helper.py — glyph ink detection, badge/tag layout constants and window paint planning.
"""
from __future__ import annotations

import subprocess
from typing import Any, Callable
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    ready_glow_profile,
    ReadyGlow,
    OutlinePlaceKey,
    banner_box_x,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
    titlebar_button_zone_px,
)
from acc_cli_windows import (  # type: ignore
    assign_present_cli_window_ids,
    publish_cli_window_ids,
)
from acc_cli_windows_paint import cx_indicator_token, paint_cli_window_id  # type: ignore




def window_id_uses_parent_relative() -> bool:
    """Say whether the window-id glyph may use a ParentRelative background.

    Parameters: none.

    Returns: False. That pixmap keeps the digits on the root instead of the frame.
    """
    print("parameters=none")
    print(False)
    return False


def pixel_is_glyph_ink(pixel: int) -> bool:
    """Return whether one X pixel belongs to the white window-id digit.

    Parameters: pixel - packed X pixel value.

    Returns: True when any channel is bright enough to be the digit.
    """
    print(f"pixel={pixel}")
    if isinstance(pixel, bool):
        print(False)
        return False
    try:
        value = int(pixel)
    except (TypeError, ValueError):
        print(False)
        return False
    bright = (
        ((value >> 16) & 255) > GLYPH_INK_MIN_CHANNEL
        or ((value >> 8) & 255) > GLYPH_INK_MIN_CHANNEL
        or (value & 255) > GLYPH_INK_MIN_CHANNEL
    )
    print(bright)
    return bright


def glyph_ink_bitmap(width: int, height: int, bright: Any) -> bytes:
    """Pack digit pixels into an LSB-first X bitmap.

    Parameters: width - bitmap width in pixels; height - bitmap height in
        pixels; bright - row-major truth values, True where the digit shows.

    Returns: packed bitmap bytes for XCreateBitmapFromData, or empty bytes
        when the size is not a real bitmap.
    """
    print(f"width={width} height={height} bright={bright}")
    if isinstance(width, bool) or isinstance(height, bool):
        print(b"")
        return b""
    try:
        columns = int(width)
        rows = int(height)
    except (TypeError, ValueError):
        print(b"")
        return b""
    if columns <= 0 or rows <= 0:
        print(b"")
        return b""
    stride = (columns + 7) // 8
    bits = bytearray(stride * rows)
    row_values = list(bright) if bright is not None else []
    for y in range(rows):
        for x in range(columns):
            index = y * columns + x
            if index < len(row_values) and row_values[index]:
                bits[y * stride + (x // 8)] |= 1 << (x % 8)
    result = bytes(bits)
    print(result)
    return result
# Workspace number badge: its own box in the same top-left corner, drawn left
# of the CX/rate-limit banner with a small gap so the two read as two separate
# markers instead of one run-on strip.
INDEX_BADGE_RGB = (0xE8, 0xEC, 0xF4)
INDEX_BADGE_GAP_X = 6
# Gap between the tags box and the age box so they read as two markers.
TAGS_GAP_X = 6
# Animated typing indicator right of the top-left window id.
DRAFT_INDICATOR_GAP_X = 6
DRAFT_INDICATOR_WIDTH = 28
DRAFT_INDICATOR_HEIGHT = 18
WORKFLOW_PANEL_TOP = 62
WORKFLOW_TEXT_OFFSET = 14
WORKFLOW_LIST_PREVIEW_LIMIT = 3
# Repaint cadence for an unchanged banner: cheap insurance against losing
# content to an expose (strips select no events) without redrawing at the
# outline's monitor-refresh poll rate.
BANNER_REDRAW_SECONDS = 1.0


def plan_window_id_paint(
    display_id: int | None,
    *,
    banner_box: tuple[int, int, int, int] | None,
    cx_text: str | None,
    cx_text_width: int,
    pad_x: int,
    pad_y: int = 0,
):
    """Plan the white window-id digits beside one identity indicator.

    Parameters: display_id - permanent numeric window id, or None; banner_box - chip
        or badge-edge box the digits sit against; cx_text - banner text that
        may start with CXn; cx_text_width - pixel width of that token; pad_x -
        horizontal padding that must stay behind the digits; pad_y - vertical
        padding that lines the digits up with the indicator text.

    Returns: the unfilled white paint, or None when the window has no id.
    """
    print(
        f"display_id={display_id} banner_box={banner_box} cx_text={cx_text} "
        f"cx_text_width={cx_text_width} pad_x={pad_x} pad_y={pad_y}"
    )
    paint = paint_cli_window_id(
        display_id,
        banner_box=banner_box,
        cx_text=cx_text,
        cx_text_width=cx_text_width,
        pad_x=pad_x,
        pad_y=pad_y,
    )
    print(paint)
    return paint


def plan_draft_indicator_box(
    drafting: bool,
    *,
    window_id_box: tuple[int, int, int, int] | None,
    banner_box: tuple[int, int, int, int] | None,
) -> tuple[int, int, int, int] | None:
    """Plan the root-relative box for the animated typing indicator right of the window id.

    Parameters: drafting - whether the terminal holds an unsent draft;
        window_id_box - (x, y, width, height) of the painted window id digits,
        or None when unnumbered; banner_box - fallback (x, y, width, height)
        of the identity chip or workspace badge.
    Returns: (x, y, width, height) in root coordinates, or None when hidden.
    """
    print(f"drafting={drafting} window_id_box={window_id_box} banner_box={banner_box}")
    if not drafting:
        print(None)
        return None
    anchor = window_id_box if window_id_box is not None else banner_box
    if anchor is None:
        print(None)
        return None
    ax, ay, aw, ah = (int(anchor[0]), int(anchor[1]), int(anchor[2]), int(anchor[3]))
    height = max(DRAFT_INDICATOR_HEIGHT, ah) if banner_box is None else max(DRAFT_INDICATOR_HEIGHT, int(banner_box[3]))
    top_y = int(banner_box[1]) if banner_box is not None else ay
    box = (ax + aw + DRAFT_INDICATOR_GAP_X, top_y, DRAFT_INDICATOR_WIDTH, height)
    print(box)
    return box


def detect_poll_seconds() -> float:
    """Poll as fast as the highest active monitor refresh (clamped)."""
    try:
        result = subprocess.run(
            ["xrandr", "--current"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        text = result.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    return outline_poll_seconds(parse_xrandr_max_refresh_hz(text))


POLL_SECONDS = detect_poll_seconds()
