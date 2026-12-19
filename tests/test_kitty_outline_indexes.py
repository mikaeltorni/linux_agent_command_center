"""test_kitty_outline checks: indexes scenarios (split from tests/test_kitty_outline.py)."""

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


def test_apply_indexes_numbers_each_workspace_from_live_samples(tmp_path, monkeypatch):
    """The helper renumbers badges per workspace from the geometry it polled."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    hosts = {}
    for note_id in ("a", "b", "c"):
        host, _ = _host_with_mock_display()
        host.set_index = MagicMock()
        hosts[note_id] = host
        app.frames[note_id] = host

    app._apply_indexes(
        {
            "a": (0, (640, 0, 640, 500)),
            "b": (0, (0, 0, 640, 500)),
            "c": (1, (640, 0, 640, 500)),
        }
    )

    assert hosts["b"].set_index.call_args[0][0] == IndexSpec(number=1)
    assert hosts["a"].set_index.call_args[0][0] == IndexSpec(number=2)
    assert hosts["c"].set_index.call_args[0][0] == IndexSpec(number=1)
    assert app._index_map == {"a": 2, "b": 1, "c": 1}


def test_apply_indexes_clears_the_badge_for_unmeasurable_frames(tmp_path, monkeypatch):
    """A frame without geometry shows no number instead of a stale one."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    host, _ = _host_with_mock_display()
    host.set_index = MagicMock()
    app.frames["gone"] = host

    app._apply_indexes({"gone": (0, None)})

    assert host.set_index.call_args[0][0] is None


def test_apply_indexes_publishes_the_numbering_for_the_focus_hotkeys(tmp_path, monkeypatch):
    """Ctrl+Super+N reads the same numbers the badges show, per workspace."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    for note_id, x11_id in (("a", 0xAA), ("b", 0xBB)):
        host, _ = _host_with_mock_display(x11_id=x11_id)
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {"a": (0, (640, 0, 640, 500)), "b": (0, (0, 0, 640, 500))}
    )

    published = {
        window.number: window for window in read_window_index(window_index_path())
    }
    assert published[1].x11_id == 0xBB
    assert published[2].x11_id == 0xAA
    assert published[1].desktop == 0
    assert (published[2].x, published[2].width) == (640, 640)


def test_apply_indexes_numbers_the_left_stack_before_the_right_monitor(tmp_path, monkeypatch):
    """A head is numbered out completely before the head below it starts.

    The badge on the portrait head sits lower in root coordinates than the one
    on the top-left head, but higher than the bottom-left head's — only the
    layout can put them in the order the operator sees.
    """
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = (
        MonitorRect(x=0, y=0, width=3840, height=2160),
        MonitorRect(x=0, y=2160, width=3840, height=2160),
        MonitorRect(x=3840, y=1166, width=2160, height=3840),
    )
    app.frames = {}
    for note_id, x11_id in (("top", 0x11), ("portrait", 0x22), ("bottom", 0x33)):
        host, _ = _host_with_mock_display(x11_id=x11_id)
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {
            "bottom": (0, (0, 3531, 1280, 704)),
            "portrait": (0, (3840, 2393, 2160, 1264)),
            "top": (0, (100, 100, 1280, 704)),
        }
    )

    assert app._index_map == {"top": 1, "bottom": 2, "portrait": 3}
    published = {
        window.note_id: window for window in read_window_index(window_index_path())
    }
    assert published["top"].monitor == 0
    assert published["portrait"].monitor == 2
    assert published["bottom"].monitor == 1


def test_apply_indexes_without_a_layout_keeps_one_global_grid(tmp_path, monkeypatch):
    """No Xinerama means no monitor ranks, not a broken numbering."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    for note_id in ("a", "b"):
        host, _ = _host_with_mock_display()
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {"a": (0, (640, 0, 640, 500)), "b": (0, (0, 0, 640, 500))}
    )

    assert app._index_map == {"b": 1, "a": 2}
    assert all(
        window.monitor is None for window in read_window_index(window_index_path())
    )


def test_apply_indexes_rewrites_the_published_file_only_on_change(tmp_path, monkeypatch):
    """The poll runs at refresh rate; an unchanged numbering must not rewrite."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    host, _ = _host_with_mock_display()
    host.set_index = MagicMock()
    app.frames["a"] = host
    samples = {"a": (0, (0, 0, 640, 500))}

    app._apply_indexes(samples)
    stamp = window_index_path().stat().st_mtime_ns
    app._apply_indexes(samples)
    assert window_index_path().stat().st_mtime_ns == stamp

    # A move to another workspace is a change, so it is published again.
    app._apply_indexes({"a": (1, (0, 0, 640, 500))})
    assert read_window_index(window_index_path())[0].desktop == 1
