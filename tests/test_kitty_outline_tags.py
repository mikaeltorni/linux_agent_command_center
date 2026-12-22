"""test_kitty_outline checks: tags scenarios (split from tests/test_kitty_outline.py)."""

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


def test_frame_host_places_tags_box_left_of_age_with_a_gap():
    """Tags sit in their own right-side box, left of ``N ago``, with a gap."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (60, 14, 11)
    _prepare_corner_labels(host)
    host.set_age(AgeSpec(since=1_000_000))
    host.set_tags(TagsSpec(names=("urgent", "review")))

    host.place(100, 200, 800, 600)

    age_box = host.age._last_box
    tags_box = host.tags._last_box
    assert age_box is not None
    assert tags_box is not None
    tags_right = tags_box[0] + tags_box[2]
    assert tags_right + TAGS_GAP_X == age_box[0]
    assert age_box[0] + age_box[2] <= 100 + 800 - 4 - TITLEBAR_BUTTON_ZONE_PX
    assert host.tags._last_text == "urgent · review"
    # CX/rate-limit stay on the left; tags must not replace them.
    host.set_banner(BannerSpec(prefix="CX2", deadline=0, rgb=(1, 2, 3)))
    host.place(100, 200, 800, 600)
    assert host.banner._last_box is not None
    assert host.banner._last_box[0] == 104


def test_empty_tags_spec_takes_no_width_and_leaves_age_unmoved():
    """No tags (or an empty spec) paints nothing and does not shift ``N ago``."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (60, 14, 11)
    _prepare_corner_labels(host)
    host.set_age(AgeSpec(since=1_000_000))
    host.set_tags(None)

    host.place(100, 200, 800, 600)

    age_x = host.age._last_box[0]
    assert host.tags.place(100, 200, 800, 4, None, None, now=1.0) == 0
    assert host.age._last_box[0] == age_x
    expected_age_x = banner_box_x(
        100,
        800,
        60 + 2 * BANNER_PAD_X,
        4,
        align="right",
        reserve=TITLEBAR_BUTTON_ZONE_PX,
    )
    assert age_x == expected_age_x

    host.set_tags(TagsSpec(names=()))
    host.place(100, 200, 800, 600)
    assert host.tags.place(100, 200, 800, 4, None, None, now=1.0) == 0
    assert host.age._last_box[0] == expected_age_x


def test_tags_protocol_line_carries_the_joined_display_names():
    """Unchanged names stay off the pipe; a clear uses the AGE-style dash."""
    spec = TagsSpec(names=("urgent", "review"), rgb=(232, 236, 244))
    line = build_frame_tags_line("n1", spec)
    assert line.startswith("TAGS n1 232 236 244 ")
    assert build_frame_tags_line("n1", None) == "TAGS n1 -"
    assert build_frame_tags_line("n1", TagsSpec(names=())) == "TAGS n1 -"


def test_helper_applies_a_tags_line_that_arrives_before_its_frame():
    """TAGS pushed ahead of UPSERT is remembered and applied to the frame."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}
    app._tags = {}

    app._handle_tags(["TAGS", "n1", "232", "236", "244", "dXJnZW50"])
    assert app._tags["n1"].text(0) == "urgent"

    app._handle_tags(["TAGS", "n1", "-"])
    assert "n1" not in app._tags


def test_frame_client_writes_each_tags_line_once_until_it_changes():
    """Unchanged tag names are not re-sent on every tracker poll."""
    from agent_note_tags import NoteTagsBanner
    from kitty_outline import OutlineFrameController

    client = object.__new__(OutlineFrameController)
    client._active = set()
    client._labels = {}
    client._ages = {}
    client._tags = {}
    written: list[str] = []
    client._write = lambda line: (written.append(line), True)[1]  # type: ignore[method-assign]

    first = NoteTagsBanner(names=("urgent",))
    renamed = NoteTagsBanner(names=("hot",))
    assert client.tags("n1", first) is True
    assert client.tags("n1", first) is True
    assert client.tags("n1", renamed) is True
    assert client.tags("n1", None) is True

    assert written[0].startswith("TAGS n1 ")
    assert written[-2].startswith("TAGS n1 ")
    assert written[0] != written[-2]
    assert written[-1] == "TAGS n1 -"
    assert client._tags == {}
