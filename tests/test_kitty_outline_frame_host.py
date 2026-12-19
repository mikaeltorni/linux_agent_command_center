"""test_kitty_outline checks: frame_host scenarios (split from tests/test_kitty_outline.py)."""

from __future__ import annotations
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from acc_window_index import read_window_index, window_index_path
from kitty_outline import AGENT_PHASE_BADGE_COLORS, FOCUSED_OUTLINE_HEX, RATE_LIMIT_OUTLINE_HEX, TITLEBAR_BUTTON_ZONE_PX, active_x11_window_id, KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, OutlinePlaceKey, banner_box_x, build_frame_age_line, build_frame_tags_line, build_outline_commands, build_outline_spec, outline_notes_from_status_entries, outline_place_needed, plan_outline_sync, rate_limited_outline_ids, resolve_outline_color, titlebar_button_zone_px
from kitty_outline_helper import BANNER_PAD_X, INDEX_BADGE_GAP_X, TAGS_GAP_X, AgeSpec, BannerSpec, FrameSpec, IndexSpec, MonitorRect, OutlineFrameHost, OutlineHelperApp, TagsSpec, TerminalBannerHost

from test_kitty_outline_common import (
    _age_banner_with_mock_display,
    _banner_with_mock_display,
    _done_place_key,
    _host_with_mock_display,
    _index_badge_with_mock_display,
    _prepare_corner_labels,
)


def test_outline_frame_host_place_skips_x11_when_unchanged():
    """Shipped place() must not call display.place when the place key matches."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 4  # one per edge on first show
    display.place.reset_mock()
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 0
    assert host.last_frame == (10, 20, 800, 600)


def test_outline_frame_host_place_redraws_when_color_or_geometry_changes():
    """Color or geometry change still drives display.place on the real path."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    display.place.reset_mock()
    host.spec = FrameSpec(
        note_id="n1",
        x11_id=0x42,
        rgb=(0xE6, 0xC2, 0x00),  # RUNNING yellow
        opacity=0.78,
        thickness=4,
    )
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 4
    display.place.reset_mock()
    host.place(50, 60, 900, 700)
    assert display.place.call_count == 4
    assert host.last_frame == (50, 60, 900, 700)


def test_outline_frame_host_place_recreates_stale_strip_before_cached_skip():
    """A WM-destroyed child strip must recover when its workspace returns."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    display.place.reset_mock()

    display.window_exists.side_effect = lambda window: window != host.wins["top"]
    display.create_strip.return_value = 99

    host.place(10, 20, 800, 600)

    assert host.wins["top"] == 99
    display.create_strip.assert_called_once_with(host.spec.rgb, host.spec.opacity)
    assert display.place.call_count == 4
