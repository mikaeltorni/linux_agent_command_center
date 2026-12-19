"""Shared helpers, fixtures, and constants for the test_kitty_outline test modules.

Split out of tests/test_kitty_outline.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from acc_window_index import read_window_index, window_index_path
from kitty_outline import AGENT_PHASE_BADGE_COLORS, FOCUSED_OUTLINE_HEX, RATE_LIMIT_OUTLINE_HEX, TITLEBAR_BUTTON_ZONE_PX, active_x11_window_id, KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, OutlinePlaceKey, banner_box_x, build_frame_age_line, build_frame_tags_line, build_outline_commands, build_outline_spec, outline_notes_from_status_entries, outline_place_needed, plan_outline_sync, rate_limited_outline_ids, resolve_outline_color, titlebar_button_zone_px
from kitty_outline_helper import BANNER_PAD_X, INDEX_BADGE_GAP_X, TAGS_GAP_X, AgeSpec, BannerSpec, FrameSpec, IndexSpec, MonitorRect, OutlineFrameHost, OutlineHelperApp, TagsSpec, TerminalBannerHost

def _done_place_key(
    frame: tuple[int, int, int, int] = (10, 20, 800, 600),
    *,
    parent: int | None = 0x100,
) -> OutlinePlaceKey:
    """Build a ready-window place key using the live outline resolver."""
    done = resolve_outline_color(None, "DONE")
    return OutlinePlaceKey(
        frame=frame,
        rgb=done.rgb,
        opacity=done.opacity,
        thickness=4,
        parent=parent,
    )


def _host_with_mock_display(
    *,
    rgb: tuple[int, int, int] = (0x22, 0xC5, 0x5E),
    opacity: float = 0.78,
    thickness: int = 4,
    x11_id: int = 0x42,
) -> tuple[OutlineFrameHost, MagicMock]:
    """Build an OutlineFrameHost without opening a real X display.

    Parameters: rgb - outline color; opacity - outline opacity; thickness - strip width;
        x11_id - simulated terminal window.
    Returns: frame host and mock display.
    """
    print(f"rgb={rgb} opacity={opacity} thickness={thickness} x11_id={x11_id}")
    display = MagicMock()
    display.toplevel_ancestor.return_value = 0x100
    display.window_geometry.return_value = (10, 20, 800, 600)
    display.window_exists.return_value = True
    host = object.__new__(OutlineFrameHost)
    host.display = display
    host.spec = FrameSpec(
        note_id="n1",
        x11_id=x11_id,
        rgb=rgb,
        opacity=opacity,
        thickness=thickness,
    )
    host.wins = {name: i + 1 for i, name in enumerate(OutlineFrameHost.EDGES)}
    host.last_frame = None
    host.last_place_key = None
    host._warned_no_sibling = False
    host.index = TerminalBannerHost(display, "n1", align="left")
    host.banner = TerminalBannerHost(display, "n1", align="left")
    host.age = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    host.tags = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    host.workflow = TerminalBannerHost(
        display, "n1", align="right", y_offset=42
    )
    host.workflow_project = ""
    host._workflow_checked_at = 0.0
    print(host, display)
    return host, display


def _banner_with_mock_display(
    *, prefix: str = "reset", deadline: int = 2_000_000_000
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a TerminalBannerHost whose X calls are recorded, not performed."""
    display = MagicMock()
    # (text_width, line_height, ascent) for the rendered countdown.
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.spec = BannerSpec(prefix=prefix, deadline=deadline, rgb=(255, 0, 0))
    banner.win = 7
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def _age_banner_with_mock_display(
    *, since: int = 1_000_000, text_width: int = 60
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a right-aligned age host whose X calls are recorded, not performed."""
    display = MagicMock()
    display.text_extents.return_value = (text_width, 14, 11)
    banner = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    banner.spec = AgeSpec(since=since)
    banner.win = 8
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def _index_badge_with_mock_display(
    *, number: int = 3, text_width: int = 20
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a number-badge host whose X calls are recorded, not performed."""
    display = MagicMock()
    display.text_extents.return_value = (text_width, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.spec = IndexSpec(number=number)
    banner.win = 9
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def _prepare_corner_labels(host: OutlineFrameHost) -> None:
    """Give every corner label a fake window so place() records X calls."""
    for label in (host.index, host.banner, host.age, host.tags, host.workflow):
        label._ensure_window = lambda: True  # type: ignore[method-assign]
        label._paint = lambda text, ascent: None  # type: ignore[method-assign]
        label.win = 11
        label._draw = object()
