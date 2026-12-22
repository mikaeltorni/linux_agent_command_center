"""test_kitty_outline checks: place scenarios (split from tests/test_kitty_outline.py)."""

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


def test_outline_place_needed_skips_identical_successive_frame_and_color():
    """Stable DONE geometry must not request another X11 place/clear/raise."""
    key = _done_place_key()
    assert outline_place_needed(key, key) is False
    # Second tick with equal values (poll loop case).
    again = _done_place_key()
    assert outline_place_needed(key, again) is False


def test_outline_place_needed_applies_first_show():
    """First show (no prior place) always redraws."""
    assert outline_place_needed(None, _done_place_key()) is True


def test_outline_place_needed_applies_on_color_change():
    """Phase transition (e.g. RUNNING → DONE) must re-place strips."""
    last = _done_place_key()
    running = resolve_outline_color(None, "RUNNING")
    desired = OutlinePlaceKey(
        frame=last.frame,
        rgb=running.rgb,
        opacity=running.opacity,
        thickness=last.thickness,
        parent=last.parent,
    )
    assert outline_place_needed(last, desired) is True


def test_outline_place_needed_applies_on_geometry_change():
    """Super+T retile / resize must re-place even when color is stable."""
    last = _done_place_key((10, 20, 800, 600))
    desired = _done_place_key((10, 20, 1200, 900))
    assert outline_place_needed(last, desired) is True


def test_outline_place_needed_applies_on_parent_or_thickness_change():
    """Reparent or thickness changes still force a place."""
    last = _done_place_key(parent=0x100)
    assert outline_place_needed(last, _done_place_key(parent=0x200)) is True
    thicker = OutlinePlaceKey(
        frame=last.frame,
        rgb=last.rgb,
        opacity=last.opacity,
        thickness=8,
        parent=last.parent,
    )
    assert outline_place_needed(last, thicker) is True
