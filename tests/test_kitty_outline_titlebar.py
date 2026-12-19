"""test_kitty_outline checks: titlebar scenarios (split from tests/test_kitty_outline.py)."""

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


def test_titlebar_button_zone_is_configurable_and_fails_safe():
    """A themed control cluster can widen the reserve; junk falls back."""
    assert titlebar_button_zone_px({}) == TITLEBAR_BUTTON_ZONE_PX
    assert titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "180"}) == 180
    assert titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "-5"}) == 0
    assert (
        titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "wide"})
        == TITLEBAR_BUTTON_ZONE_PX
    )


def test_age_protocol_line_carries_only_the_absolute_instant():
    """The helper ticks ``N ago`` locally, so the pipe stays quiet."""
    assert build_frame_age_line("n1", AgeSpec(since=1_700_000_000)) == (
        "AGE n1 125 130 140 1700000000"
    )
    assert build_frame_age_line("n1", None) == "AGE n1 -"


def test_age_protocol_line_marks_a_live_run_timer():
    """A running terminal ticks a ``12:34`` clock instead of a file age."""
    spec = AgeSpec(since=1_700_000_000, rgb=(230, 194, 0), running=True)

    assert build_frame_age_line("n1", spec) == "AGE n1 230 194 0 1700000000 run"


def test_helper_reads_the_run_mode_from_an_age_line():
    """The helper renders the run timer only when the line asks for it."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}

    app._handle_age(["AGE", "n1", "230", "194", "0", "1700000000", "run"])
    assert app._ages["n1"].running is True
    assert app._ages["n1"].text(1_700_000_754) == "12:34"

    # A line without the mode token keeps the historical age rendering.
    app._handle_age(["AGE", "n1", "125", "130", "140", "1700000000"])
    assert app._ages["n1"].running is False
    assert app._ages["n1"].text(1_700_000_754) == "12m ago"


def test_waiting_reset_age_protocol_ticks_negative_countdown():
    spec = AgeSpec(since=1_700_000_082, rgb=(181, 215, 71), waiting_reset=True)
    assert build_frame_age_line("n1", spec) == "AGE n1 181 215 71 1700000082 wait"
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}
    app._handle_age(["AGE", "n1", "181", "215", "71", "1700000082", "wait"])
    assert app._ages["n1"].text(1_700_000_000) == "-1:22"


def test_helper_applies_an_age_line_that_arrives_before_its_frame():
    """An AGE pushed ahead of UPSERT is remembered and applied to the frame."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}

    app._handle_age(["AGE", "n1", "125", "130", "140", "1700000000"])
    assert app._ages["n1"] == AgeSpec(since=1_700_000_000, rgb=(125, 130, 140))

    app._handle_age(["AGE", "n1", "-"])
    assert "n1" not in app._ages


def test_frame_client_writes_each_age_once_until_it_changes():
    """Unchanged ages are not re-sent; the helper keeps ticking its own clock."""
    from agent_activity_age import ActivityAgeBanner
    from kitty_outline import OutlineFrameController

    client = object.__new__(OutlineFrameController)
    client._active = set()
    client._labels = {}
    client._ages = {}
    written: list[str] = []
    client._write = lambda line: (written.append(line), True)[1]  # type: ignore[method-assign]

    assert client.age("n1", ActivityAgeBanner(since=1_700_000_000)) is True
    assert client.age("n1", ActivityAgeBanner(since=1_700_000_000)) is True
    assert client.age("n1", ActivityAgeBanner(since=1_700_000_060)) is True
    assert client.age("n1", None) is True

    assert written == [
        "AGE n1 125 130 140 1700000000",
        "AGE n1 125 130 140 1700000060",
        "AGE n1 -",
    ]
    assert client._ages == {}
