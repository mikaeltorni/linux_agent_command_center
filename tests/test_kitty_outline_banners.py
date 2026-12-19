"""test_kitty_outline checks: banners scenarios (split from tests/test_kitty_outline.py)."""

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


def test_rate_limit_banner_sits_in_the_top_left_corner():
    """The banner hugs the frame's top-left corner, just inside the outline."""
    banner, display = _banner_with_mock_display()

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)

    display.place.assert_called_once()
    place_x, place_y = display.place.call_args[0][1:3]
    assert (place_x, place_y) == (104, 204)


def test_rate_limit_banner_stays_left_when_the_terminal_is_wide():
    """A wider terminal must not push the banner toward the center."""
    narrow, narrow_display = _banner_with_mock_display()
    narrow.place(0, 0, 400, thickness=4, parent=None, offset=None, now=1.0)
    wide, wide_display = _banner_with_mock_display()
    wide.place(0, 0, 2400, thickness=4, parent=None, offset=None, now=1.0)

    assert narrow_display.place.call_args[0][1] == wide_display.place.call_args[0][1]


def test_activity_age_label_clears_the_window_control_buttons():
    """The grey age sits left of minimize/maximize/close, never under them."""
    banner, display = _age_banner_with_mock_display(text_width=60)

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1_000_060)

    place_x, place_y = display.place.call_args[0][1:3]
    box_width = display.place.call_args[0][3]
    right_edge = place_x + box_width
    assert place_y == 204  # same top inset as the CX banner
    assert right_edge <= 100 + 800 - 4 - TITLEBAR_BUTTON_ZONE_PX


def test_activity_age_label_tracks_the_right_edge_of_a_wider_terminal():
    """Right alignment follows the frame width instead of hugging the left."""
    narrow, narrow_display = _age_banner_with_mock_display()
    narrow.place(0, 0, 400, thickness=4, parent=None, offset=None, now=1_000_060)
    wide, wide_display = _age_banner_with_mock_display()
    wide.place(0, 0, 2400, thickness=4, parent=None, offset=None, now=1_000_060)

    assert (
        wide_display.place.call_args[0][1] - narrow_display.place.call_args[0][1]
        == 2000
    )


def test_activity_age_label_never_overlaps_the_top_left_banner():
    """A tiny terminal clamps the age back to the left inset instead of off-frame."""
    banner, display = _age_banner_with_mock_display(text_width=60)

    banner.place(10, 20, 120, thickness=4, parent=None, offset=None, now=1_000_060)

    assert display.place.call_args[0][1] == 14


def test_activity_age_label_renders_the_notes_app_token():
    """The painted text is the same ``N ago`` token the notes rows show."""
    banner, _ = _age_banner_with_mock_display(since=1_000_000)
    painted: list[str] = []
    banner._paint = lambda text, ascent: painted.append(text)  # type: ignore[method-assign]

    banner.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1_000_125)

    assert painted == ["2m ago"]


def test_age_label_is_hidden_without_a_known_activity_instant():
    """An unknown instant paints nothing at all."""
    banner, display = _age_banner_with_mock_display(since=0)

    banner.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1_000_125)

    display.place.assert_not_called()
