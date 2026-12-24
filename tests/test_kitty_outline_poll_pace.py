"""The outline helper polls slowly while nothing moves and at full rate when it does."""

from __future__ import annotations

import itertools
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import kitty_outline_helper as helper

FULL_RATE = 1 / 120


def _count_polls(monkeypatch: pytest.MonkeyPatch, snapshots, editor_host) -> int:
    """Run the real loop for ten simulated seconds.

    Parameters: monkeypatch - pytest patcher; snapshots - values each poll returns;
        editor_host - frame being edited, or None.
    Returns: number of geometry polls.
    """
    print(f"editor_host={editor_host}")
    app = object.__new__(helper.OutlineHelperApp)
    app.frames, app.shell_pause = {}, SimpleNamespace(active=False)
    app.summary_editor = MagicMock(host=editor_host)
    app._shell_restarting = MagicMock(return_value=False)
    app._shutdown = MagicMock()
    app._poll_geometries = MagicMock(side_effect=lambda: next(snapshots))
    clock = [100.0]
    read_fd, write_fd = os.pipe()

    def fake_select(_read, _write, _error, timeout):
        """Advance the clock. Parameters: select arguments. Returns: ready lists."""
        # A real clock always advances, even when the wait rounds to nothing.
        clock[0] += max(timeout, 1e-4)
        ready = clock[0] >= 110.0
        if ready:
            os.write(write_fd, b"QUIT\n")
        return ([read_fd] if ready else []), [], []

    names = helper.OutlineHelperApp.run.__globals__
    monkeypatch.setitem(names, "POLL_SECONDS", FULL_RATE)
    monkeypatch.setitem(names, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setitem(names, "select", SimpleNamespace(select=fake_select))
    with os.fdopen(read_fd) as stdin:
        monkeypatch.setattr("sys.stdin", stdin)
        assert app.run() == 0
    os.close(write_fd)
    print(app._poll_geometries.call_count)
    return app._poll_geometries.call_count


@pytest.mark.parametrize(
    ("moving", "editor_host", "low", "high"),
    [(False, None, 250, 420), (True, None, 1000, 1250), (False, "frame", 1000, 1250)],
    ids=["still", "moving", "editing"],
)
def test_loop_slows_down_only_while_still(monkeypatch, moving, editor_host, low, high) -> None:
    """Ten still seconds need far fewer polls than ten moving or editing ones.

    Parameters: monkeypatch - pytest patcher; moving - whether windows move;
        editor_host - frame being edited; low, high - accepted poll counts.
    Returns: None.
    """
    print(f"moving={moving} editor_host={editor_host} low={low} high={high}")
    snapshots = itertools.count() if moving else itertools.repeat("same")
    assert low <= _count_polls(monkeypatch, snapshots, editor_host) <= high
    print(None)


def _polling_app(box, desktop=0, focused=9):
    """Build a helper whose display reports one window.

    Parameters: box - window geometry; desktop - current workspace; focused - focused frame.
    Returns: helper with one tracked frame.
    """
    print(f"box={box} desktop={desktop} focused={focused}")
    app = object.__new__(helper.OutlineHelperApp)
    app.display = MagicMock()
    app.display.cardinals.side_effect = lambda _win, name: {"_NET_CURRENT_DESKTOP": (desktop,), "_NET_WM_DESKTOP": (0,)}.get(name, ())
    app.display.client_box.return_value = box
    app.display.focused_toplevel.return_value = focused
    app.frames = {"n1": SimpleNamespace(spec=SimpleNamespace(x11_id=77))}
    app._shell_restarting = MagicMock(return_value=False)
    app._apply_indexes = app._apply_cli_ids = MagicMock()
    app._place_host = MagicMock(return_value=False)
    print(object.__repr__(app))
    return app


def test_snapshot_changes_with_window_focus_and_workspace() -> None:
    """Every visible change must bring the full poll rate back.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    still = _polling_app((1, 2, 300, 400))._poll_geometries()
    assert still is not None
    assert still == _polling_app((1, 2, 300, 400))._poll_geometries()
    assert still != _polling_app((2, 2, 300, 400))._poll_geometries()
    assert still != _polling_app((1, 2, 300, 400), desktop=1)._poll_geometries()
    assert still != _polling_app((1, 2, 300, 400), focused=8)._poll_geometries()
    print(None)


def test_unknown_workspace_is_read_again_from_the_display() -> None:
    """An unreadable workspace must not crash frame placement.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    app = object.__new__(helper.OutlineHelperApp)
    app.display, app.summary_editor = MagicMock(), MagicMock()
    app.display.cardinals.return_value = ()
    app.display.window_is_hidden.return_value = False
    app._current_desktop_cache, app._focused_toplevel_cache = None, None
    host = MagicMock(last_frame=None)
    app._place_host(host, (0, (1, 2, 300, 400)))
    host.place.assert_called_once_with(1, 2, 300, 400, focused_toplevel=None)
    app.display.cardinals.assert_called_once_with(app.display.root, "_NET_CURRENT_DESKTOP")
    print(None)
