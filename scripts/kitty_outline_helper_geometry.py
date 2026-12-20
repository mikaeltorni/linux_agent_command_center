"""kitty_outline_helper.py — window geometry, frame extents and desktop readers (xwininfo/xdotool fallbacks).
"""
from __future__ import annotations

import shutil
import subprocess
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




def read_window_geometry(x11_id: int) -> tuple[int, int, int, int] | None:
    """Return the **visible** window box ``(x, y, w, h)`` for outlining.

    Uses the client Absolute size expanded only by ``_NET_FRAME_EXTENTS``
    (titlebar). Does **not** use the WM reparent parent box — that includes
    CSD drop shadows and makes Super+T outlines look loose / spilled into
    neighboring tiles.
    """
    if not x11_id:
        return None
    frame = _geometry_from_client_and_frame_extents(x11_id)
    if frame is not None:
        return frame
    return _geometry_from_xdotool_and_extents(x11_id)


def _parse_xwininfo_fields(text: str) -> dict[str, int]:
    """Parse Absolute/Relative/Width/Height integers from xwininfo output."""
    fields: dict[str, int] = {}
    for line in (text or "").splitlines():
        stripped = line.strip()
        for key, prefix in (
            ("abs_x", "Absolute upper-left X:"),
            ("abs_y", "Absolute upper-left Y:"),
            ("rel_x", "Relative upper-left X:"),
            ("rel_y", "Relative upper-left Y:"),
            ("width", "Width:"),
            ("height", "Height:"),
        ):
            if stripped.startswith(prefix):
                try:
                    fields[key] = int(stripped.split(":", 1)[1].strip())
                except ValueError:
                    pass
    return fields


def _parse_parent_window_id(tree_text: str) -> str | None:
    """Return the parent window id token from ``xwininfo -tree`` output."""
    for line in (tree_text or "").splitlines():
        if "Parent window id:" not in line:
            continue
        # e.g. '  Parent window id: 0x800031 "title"'
        parts = line.split("Parent window id:", 1)[1].strip().split()
        if parts:
            return parts[0]
    return None


def read_frame_extents(x11_id: int) -> tuple[int, int, int, int]:
    """Return ``(left, right, top, bottom)`` from ``_NET_FRAME_EXTENTS``.

    Missing/unreadable property → ``(0, 0, 0, 0)`` so the client box is used
    as-is (still better than the shadow parent box).
    """
    try:
        prop = subprocess.run(
            ["xprop", "-id", str(int(x11_id)), "_NET_FRAME_EXTENTS"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0, 0, 0, 0
    if prop.returncode != 0 or "=" not in (prop.stdout or ""):
        return 0, 0, 0, 0
    raw = prop.stdout.split("=", 1)[1]
    nums: list[int] = []
    for token in raw.replace(",", " ").split():
        try:
            nums.append(int(token))
        except ValueError:
            continue
    if len(nums) < 4:
        return 0, 0, 0, 0
    left, right, top, bottom = (max(0, int(v)) for v in nums[:4])
    return left, right, top, bottom


def _geometry_from_client_and_frame_extents(
    x11_id: int,
) -> tuple[int, int, int, int] | None:
    """Client Absolute + size, expanded only by ``_NET_FRAME_EXTENTS``.

    This hugs the visible window (titlebar + client) without CSD drop shadows
    that inflate the WM reparent parent and look wrong after Super+T.
    """
    xwininfo = shutil.which("xwininfo")
    if not xwininfo:
        return None
    wid = str(int(x11_id))
    try:
        client = subprocess.run(
            [xwininfo, "-id", wid],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if client.returncode != 0:
        return None
    fields = _parse_xwininfo_fields(client.stdout or "")
    if not all(k in fields for k in ("abs_x", "abs_y", "width", "height")):
        return None
    left, right, top, bottom = read_frame_extents(x11_id)
    return frame_geometry_from_client_and_extents(
        fields["abs_x"],
        fields["abs_y"],
        fields["width"],
        fields["height"],
        left=left,
        right=right,
        top=top,
        bottom=bottom,
    )


def _geometry_from_xdotool_and_extents(
    x11_id: int,
) -> tuple[int, int, int, int] | None:
    """Return ``(x, y, w, h)`` from xdotool plus frame extents, or None on failure."""
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "getwindowgeometry", "--shell", str(int(x11_id))],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    values: dict[str, int] = {}
    for line in (result.stdout or "").splitlines():
        if "=" not in line:
            continue
        key, raw = line.split("=", 1)
        try:
            values[key.strip()] = int(raw.strip())
        except ValueError:
            continue
    try:
        cx, cy = values["X"], values["Y"]
        cw, ch = values["WIDTH"], values["HEIGHT"]
    except KeyError:
        return None
    # xdotool X/Y can include client offsets inconsistently; still expand by
    # EWMH extents only (never the shadow parent box).
    left, right, top, bottom = read_frame_extents(x11_id)
    return frame_geometry_from_client_and_extents(
        cx, cy, cw, ch, left=left, right=right, top=top, bottom=bottom
    )


def read_window_desktop(x11_id: int) -> int | None:
    """Return the 0-based virtual desktop of an X11 window, or None.

    Uses ``xdotool get_desktop_for_window`` (EWMH ``_NET_WM_DESKTOP``).
    """
    if not x11_id:
        return None
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "get_desktop_for_window", str(int(x11_id))],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None


def read_current_desktop() -> int | None:
    """Return the 0-based currently viewed virtual desktop, or None."""
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "get_desktop"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None
