"""One layout pass reads all terminals together and skips frames that did not change."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import kitty_outline_helper as helper  # noqa: E402

WINDOW, FRAME = 77, 700


def _state(**changes: object) -> dict[str, object]:
    """Build one terminal's state as the native library reports it.

    Parameters: changes - fields that differ from a visible terminal.
    Returns: the state.
    """
    print(f"changes={changes}")
    result = {"client_box": [10, 60, 300, 200], "geometry": [0, 37, 300, 200],
              "extents": [0, 0, 37, 0], "desktop": [2], "hidden": False,
              "toplevel": FRAME, "toplevel_geometry": [10, 23, 300, 237],
              "toplevel_children": [WINDOW, 701]} | changes
    print(result)
    return result


def _display(monkeypatch: pytest.MonkeyPatch, answer: object) -> helper.X11Display:
    """Build a display whose native reads give one answer.

    Parameters: monkeypatch - pytest patcher; answer - states or an exception.
    Returns: the display, without a server connection.
    """
    print(f"monkeypatch={monkeypatch} answer={answer}")
    display = object.__new__(helper.X11Display)
    display.dpy, display.root = 1, 1
    monkeypatch.setattr(helper, "_X11", MagicMock())
    call = MagicMock(side_effect=answer) if isinstance(answer, Exception) else MagicMock(return_value=answer)
    monkeypatch.setattr(helper.acc_native, "call", call)
    print(object.__repr__(display))
    return display


def test_loaded_windows_answer_without_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every per-terminal question is answered from the shared read.

    Parameters: monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    display = _display(monkeypatch, [_state()])
    display.load_windows([WINDOW])
    helper._X11.reset_mock()
    display.load_children(FRAME)
    assert display.window_exists(701)
    assert display.client_box(WINDOW) == (10, 60, 300, 200)
    assert display.cardinals(WINDOW, "_NET_FRAME_EXTENTS") == (0, 0, 37, 0)
    assert display.cardinals(WINDOW, "_NET_WM_DESKTOP") == (2,)
    assert display.window_is_hidden(WINDOW) is False
    assert display.toplevel_ancestor(WINDOW) == FRAME
    assert display.window_geometry(WINDOW) == (0, 37, 300, 200)
    assert display.window_geometry(FRAME) == (10, 23, 300, 237)
    assert helper._X11.mock_calls == []
    display.forget_windows()
    assert display.loaded_window(WINDOW) is None
    print(None)


def test_closed_window_has_no_box(monkeypatch: pytest.MonkeyPatch) -> None:
    """A terminal that closed during the read counts as gone.

    Parameters: monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    gone = _state(client_box=None, geometry=None, extents=[], desktop=[], toplevel=None,
                  toplevel_geometry=None, toplevel_children=[])
    display = _display(monkeypatch, [gone])
    display.load_windows([WINDOW])
    assert display.client_box(WINDOW) is None
    assert display.window_geometry(WINDOW) is None
    assert display.toplevel_ancestor(WINDOW) is None
    print(None)


@pytest.mark.parametrize("error", [OSError("missing"), RuntimeError("no display")])
def test_missing_library_falls_back_to_single_reads(
        monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """The outlines keep working without the native library.

    Parameters: monkeypatch - pytest patcher; error - failure of the library.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} error={error!r}")
    display = _display(monkeypatch, error)
    display.load_windows([WINDOW])
    assert display.loaded_window(WINDOW) is None
    print(None)


@pytest.mark.parametrize(("change", "settled"), [
    ("none", True), ("moved", False), ("focus", False), ("workspace", False), ("number", False),
    ("collapsed", False), ("pulse", False), ("editing", False), ("time", False),
])
def test_only_unchanged_frames_rest(
        monkeypatch: pytest.MonkeyPatch, change: str, settled: bool) -> None:
    """A frame is laid out again at once after any visible change.

    Parameters: monkeypatch - pytest patcher; change - what differs in the
        second pass; settled - whether that pass may skip the frame.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} change={change} settled={settled}")
    clock = [100.0]
    monkeypatch.setattr(helper.time, "monotonic", lambda: clock[0])
    states = [_state()]
    app = object.__new__(helper.OutlineHelperApp)
    app.display = SimpleNamespace(loaded_window=lambda _window: states[0])
    app.summary_editor = SimpleNamespace(host=None)
    app._current_desktop_cache, app._focused_toplevel_cache, app._index_map = 2, FRAME, {"n": 1}
    pulse = SimpleNamespace(started=None, focus_started=None)
    host = SimpleNamespace(spec=SimpleNamespace(x11_id=WINDOW, note_id="n"), display_id=3,
                           ready_glow=pulse, workflow=SimpleNamespace(_workflow_collapsed=False))
    assert app._settled(host) is False
    if change == "moved":
        states[0] = _state(client_box=[11, 60, 300, 200])
    elif change == "focus":
        app._focused_toplevel_cache = 5
    elif change == "workspace":
        app._current_desktop_cache = 0
    elif change == "number":
        app._index_map = {"n": 2}
    elif change == "collapsed":
        host.workflow._workflow_collapsed = True
    elif change == "pulse":
        pulse.started = 99.0
    elif change == "editing":
        app.summary_editor.host = host
    clock[0] += 0.3 if change == "time" else 0.1
    assert app._settled(host) is settled
    print(None)
