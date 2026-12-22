"""test_session_prompt_history checks: popup scenarios (split from tests/test_session_prompt_history.py)."""

from __future__ import annotations
import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
import session_prompt_history

from test_session_prompt_history_common import (
    _FakeGeometry,
    _write,
    _write_vibe_session,
)


def test_popup_passes_formatted_history_and_message_offsets_to_dialog(monkeypatch):
    calls = []
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(
        session_prompt_history, "_run_history_popup",
        lambda title, body, starts, _images: calls.append((title, body, starts)) or 0,
    )

    session_prompt_history.show_prompt_history_popup("A <title>", ["one", "two\nlines"])

    assert calls == [("A <title>", "one\n\ntwo\nlines\n", [0, 5])]


def test_popup_displays_agent_and_user_turns_in_order(monkeypatch):
    calls = []
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(
        session_prompt_history, "_run_history_popup",
        lambda title, body, starts, _images: calls.append((body, starts)) or 0,
    )
    session_prompt_history.show_prompt_history_popup("History", [
        {"role": "user", "text": "hello"}, {"role": "agent", "text": "hi"},
    ])
    assert calls == [("\thello\n\nhi\n", [0, 8])]
    assert session_prompt_history._popup_turn({"role": "user", "text": "first\nsecond"}) == (
        "\tfirst\n\tsecond\n\n"
    )
    assert session_prompt_history._popup_turn(
        {"role": "work", "text": "Agent worked for 1h 26 minutes with 2 messages"}
    ) == "Agent worked for 1h 26 minutes with 2 messages\n\n"


def test_escape_and_close_responses_dismiss_the_history_popup_successfully():
    assert session_prompt_history._popup_response_status(-4, (-4, -6, -7)) == 0
    assert session_prompt_history._popup_response_status(0, (-4, -6, -7)) == 0


def test_popup_size_tracks_focused_window_geometry(monkeypatch):
    """Size the public popup from focused frame extents with a primary fallback.

    Parameters: monkeypatch - pytest fixture for restoring module and GUI patches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    active_window = Mock()
    active_window.get_frame_extents.return_value = SimpleNamespace(x=200, y=100, width=1000, height=600)
    active_monitor = Mock()
    active_monitor.get_workarea.return_value = SimpleNamespace(width=2400, height=1600)
    primary_monitor = Mock()
    primary_monitor.get_workarea.return_value = SimpleNamespace(x=0, y=0, width=1200, height=800)
    display = Mock()
    display.get_monitor_at_window.return_value = active_monitor
    display.get_primary_monitor.return_value = primary_monitor
    screen = Mock()
    screen.get_active_window.side_effect = [active_window, None]

    active_dialog = Mock()
    fallback_dialog = Mock()
    active_dialog.run.return_value = -4
    fallback_dialog.run.return_value = -4
    scrolled = Mock()
    text_view = Mock()
    text_buffer = Mock()
    text_buffer.get_line_count.return_value = 0
    text_view.get_buffer.return_value = text_buffer
    adjustment = Mock()
    adjustment.get_value.return_value = 0
    adjustment.get_page_size.return_value = 1
    scrolled.get_vadjustment.return_value = adjustment
    gtk = SimpleNamespace(
        Dialog=Mock(side_effect=[active_dialog, fallback_dialog]),
        DialogFlags=SimpleNamespace(MODAL=1),
        ResponseType=SimpleNamespace(CLOSE=-4, DELETE_EVENT=-5, CANCEL=-6, NONE=0),
        WindowPosition=SimpleNamespace(CENTER=1),
        PolicyType=SimpleNamespace(AUTOMATIC=1, ALWAYS=2),
        ShadowType=SimpleNamespace(IN=1),
        ScrolledWindow=Mock(return_value=scrolled),
        TextView=Mock(return_value=text_view),
        WrapMode=SimpleNamespace(WORD_CHAR=1),
        Label=Mock(side_effect=[Mock(), Mock(), Mock(), Mock()]),
    )
    gdk = SimpleNamespace(
        Display=SimpleNamespace(get_default=Mock(return_value=display)),
        Screen=SimpleNamespace(get_default=Mock(return_value=screen)),
        ModifierType=SimpleNamespace(CONTROL_MASK=1),
        WindowHints=SimpleNamespace(MAX_SIZE=4),
        Geometry=_FakeGeometry,
        keyval_name=Mock(),
    )
    repository = ModuleType("gi.repository")
    repository.Gdk = gdk
    repository.Gtk = gtk
    repository.Pango = SimpleNamespace(FontDescription=Mock())
    gi = ModuleType("gi")
    gi.require_version = Mock()
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", Mock())

    assert session_prompt_history.show_prompt_history_popup("History", ["first"]) == 0
    active_dialog.set_default_size.assert_called_once_with(750, 450)
    active_dialog.move.assert_called_with(325, 175)
    scrolled.set_policy.assert_called_once_with(2, 1)
    active_window.get_frame_extents.assert_called_once_with()
    display.get_monitor_at_window.assert_called_once_with(active_window)
    hints = active_dialog.set_geometry_hints.call_args[0][1]
    assert (hints.max_width, hints.max_height) == (1800, 1200)

    assert session_prompt_history.show_prompt_history_popup("History", ["first"]) == 0
    fallback_dialog.set_default_size.assert_called_once_with(900, 600)
    fallback_dialog.move.assert_called_with(150, 100)
    display.get_primary_monitor.assert_called_once_with()
    fallback_hints = fallback_dialog.set_geometry_hints.call_args[0][1]
    assert (fallback_hints.max_width, fallback_hints.max_height) == (900, 600)
    print(None)


def test_popup_geometry_never_exceeds_three_quarters_of_the_screen():
    """Cap the popup at 75% of the reference rect, centered within it.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    full_screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    assert session_prompt_history._popup_geometry(full_screen, screen) == (1800, 1200, 300, 200)
    tiled_window = SimpleNamespace(x=200, y=100, width=1000, height=600)
    assert session_prompt_history._popup_geometry(tiled_window, screen) == (750, 450, 325, 175)
    assert session_prompt_history.POPUP_SCREEN_SHARE == 0.75
    print(None)


def test_popup_geometry_caps_at_three_quarters_of_the_screen_workarea():
    """Hard-cap the popup at 75% of the monitor work area, not the window frame.

    A focused window's frame extents can exceed the screen (decorations,
    overscan); the popup must still never take more than 75% of the screen
    vertically or horizontally.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    oversized_frame = SimpleNamespace(x=-16, y=-8, width=2432, height=1648)
    width, height, popup_x, popup_y = session_prompt_history._popup_geometry(oversized_frame, screen)
    assert (width, height) == (1800, 1200)
    assert height <= int(screen.height * 0.75)
    assert width <= int(screen.width * 0.75)
    assert (popup_x, popup_y) == (300, 216)
    assert session_prompt_history._screen_cap(screen) == (1800, 1200)
    print(None)


def test_popup_message_layout_keeps_multiline_turns_as_one_navigation_unit():
    body, message_starts = session_prompt_history._popup_message_layout([
        {"role": "user", "text": "first line\ncontinued"},
        {"role": "agent", "text": "answer"},
        "last prompt",
    ])

    first = "\tfirst line\n\tcontinued\n\n"
    second = "answer\n\n"
    third = "last prompt\n"
    assert body == first + second + third
    assert message_starts == [0, len(first), len(first + second)]


def test_ctrl_arrows_jump_to_adjacent_messages_and_stop_at_boundaries():
    body, message_starts = session_prompt_history._popup_message_layout([
        {"role": "user", "text": "first line\ncontinued"},
        {"role": "agent", "text": "answer"},
    ])
    moved = []

    assert session_prompt_history._handle_history_navigation(
        "Down", True, body.index("continued") + 2, message_starts, moved.append,
    ) is True
    assert moved == [message_starts[1]]

    moved.clear()
    assert session_prompt_history._handle_history_navigation(
        "Up", True, message_starts[1] + 2, message_starts, moved.append,
    ) is True
    assert moved == [message_starts[0]]

    moved.clear()
    assert session_prompt_history._handle_history_navigation(
        "Up", True, message_starts[0], message_starts, moved.append,
    ) is True
    assert moved == []
    assert session_prompt_history._handle_history_navigation(
        "Down", False, message_starts[0], message_starts, moved.append,
    ) is False
    assert moved == []


def test_prompt_history_scroll_indicators_count_lines_outside_visible_region():
    assert session_prompt_history._history_navigation_labels(
        total_lines=12, first_visible_line=3, last_visible_line=8,
    ) == (
        "… 3 lines available above",
        "… 3 lines below",
    )


def test_prompt_history_scroll_indicators_report_zero_at_both_edges():
    assert session_prompt_history._history_navigation_labels(
        total_lines=5, first_visible_line=0, last_visible_line=4,
    ) == (
        "… 0 lines available above",
        "… 0 lines below",
    )


def test_prompt_history_scroll_indicators_pluralize_single_remaining_line():
    assert session_prompt_history._history_navigation_labels(
        total_lines=6, first_visible_line=1, last_visible_line=4,
    ) == (
        "… 1 line available above",
        "… 1 line below",
    )


def test_prompt_history_popup_refreshes_indicators_from_scroll_position():
    class Iter:
        def __init__(self, line):
            self._line = line

        def get_line(self):
            return self._line

    class Buffer:
        def get_line_count(self):
            return 12

    class TextView:
        def get_buffer(self):
            return Buffer()

        def get_line_at_y(self, y):
            return Iter(min(y // 10, 11)), (y // 10) * 10

    class Adjustment:
        def get_value(self):
            return 30

        def get_page_size(self):
            return 60

    class Label:
        def __init__(self):
            self.text = ""

        def set_text(self, text):
            self.text = text

    above = Label()
    below = Label()
    session_prompt_history._update_prompt_history_navigation(
        TextView(), Adjustment(), above, below,
    )
    assert above.text == "… 3 lines available above"
    assert below.text == "… 3 lines below"
