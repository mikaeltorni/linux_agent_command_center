"""test_kitty_outline checks: corners scenarios (split from tests/test_kitty_outline.py)."""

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


def test_banner_box_x_places_each_corner():
    """The shared geometry rule anchors left labels and insets right ones."""
    assert banner_box_x(100, 800, 60, 4, align="left") == 104
    assert banner_box_x(100, 800, 60, 4, align="right", reserve=132) == 704


def test_banner_box_x_indents_left_labels_past_the_number_badge():
    """The CX banner starts after the badge; the right corner ignores indent."""
    assert banner_box_x(100, 800, 60, 4, align="left", indent=30) == 134
    assert banner_box_x(100, 800, 60, 4, align="right", reserve=132, indent=30) == 704


def test_index_badge_shows_the_plain_number_in_the_top_left_corner():
    """The badge is its own box hugging the corner, showing just the number."""
    badge, display = _index_badge_with_mock_display(number=4)

    width = badge.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)

    assert IndexSpec(number=4).text(1.0) == "4"
    place_x, place_y = display.place.call_args[0][1:3]
    assert (place_x, place_y) == (104, 204)
    assert width == 20 + 2 * BANNER_PAD_X


def test_place_returns_zero_width_when_nothing_is_shown():
    """A cleared badge reports no width, so the banner keeps the corner."""
    badge, _ = _index_badge_with_mock_display()
    badge.update_spec(None)

    assert badge.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1.0) == 0


def test_frame_host_indents_the_cx_banner_past_the_badge_with_a_gap():
    """Badge and CX marker are two boxes with a small gap, badge first."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (20, 14, 11)
    _prepare_corner_labels(host)
    host.set_index(IndexSpec(number=2))
    host.set_banner(BannerSpec(prefix="reset", deadline=2_000_000_000, rgb=(1, 2, 3)))

    host.place(100, 200, 800, 600)

    badge_width = 20 + 2 * BANNER_PAD_X
    assert host.banner.indent == badge_width + INDEX_BADGE_GAP_X
    assert host.index._last_box[0] == 104
    assert host.banner._last_box[0] == 104 + badge_width + INDEX_BADGE_GAP_X


def test_frame_host_without_a_badge_leaves_the_banner_in_the_corner():
    """Clearing the number restores the CX banner's original corner position."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (20, 14, 11)
    _prepare_corner_labels(host)
    host.set_index(None)
    host.set_banner(BannerSpec(prefix="reset", deadline=2_000_000_000, rgb=(1, 2, 3)))

    host.place(100, 200, 800, 600)

    assert host.banner.indent == 0
    assert host.banner._last_box[0] == 104
