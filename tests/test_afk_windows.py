"""Replay a multi-monitor standby collapse through the X11 window helper."""
import io
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock


def test_displaced_windows(monkeypatch, capsys):
    """Recover individual terminals and apps while ignoring unrelated windows.
    Parameters: monkeypatch - simulated desktop modules and input; capsys - helper pipe.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    monkeypatch.setenv("GDK_SCALE", "1")
    monkeypatch.setenv("GDK_BACKEND", "x11")
    helper = Path(__file__).resolve().parents[1] / "scripts/afk_windows.py"
    desktop = Mock()
    desktop.Wnck.WindowMoveResizeMask = SimpleNamespace(X=1, Y=2, WIDTH=4, HEIGHT=8)
    screen = desktop.Wnck.Screen.get_default.return_value
    display = desktop.Gdk.Display.get_default.return_value
    display.get_n_monitors.return_value = 2
    display.get_monitor.side_effect = lambda i: SimpleNamespace(
        get_geometry=lambda: SimpleNamespace(x=i * 1920, y=0, width=1920, height=1080))
    monkeypatch.setitem(sys.modules, "gi", SimpleNamespace(require_version=lambda *a: None, repository=desktop))
    monkeypatch.setitem(sys.modules, "gi.repository", desktop)
    windows = []
    for xid, app in enumerate(["kitty", "kitty", "editor", "browser", "closed", "reused", "panel", "primary",
                               "maximized", "untouched"], 1):
        win = Mock()
        win.get_xid.return_value = xid
        win.get_pid.return_value = 300 + xid
        win.get_class_group_name.return_value = app
        win.is_skip_tasklist.return_value = app == "panel"
        win.is_maximized.return_value = app == "maximized"
        win.is_fullscreen.return_value = False
        win.get_geometry.return_value = (100 if app == "primary" else 2000, xid * 50, 800, 600)
        windows.append(win)
    screen.get_windows.return_value = windows
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    capsys.readouterr()
    runpy.run_path(str(helper), run_name="__main__")
    snapshot = capsys.readouterr().out
    assert json.loads(snapshot)
    for win in windows:
        win.set_geometry.assert_not_called()
    for win in windows[:3] + windows[5:9]:
        win.get_geometry.return_value = (50, 70, 800, 600)
    windows[5].get_pid.return_value = 999
    windows[8].is_maximized.return_value = False
    screen.get_windows.return_value = windows[:4] + windows[5:]
    monkeypatch.setattr(sys, "stdin", io.StringIO(snapshot))
    runpy.run_path(str(helper), run_name="__main__")
    for xid, win in enumerate(windows[:3], 1):
        assert win.set_geometry.call_args.args[-4:] == (2000, xid * 50, 800, 600)
    assert windows[7].set_geometry.call_args.args[-4:] == (100, 400, 800, 600), "same monitor, wrong place"
    assert windows[8].set_geometry.call_args.args[-4:] == (2000, 450, 800, 600)
    windows[8].maximize.assert_called_once_with()
    for win in windows[3:7] + windows[9:]:
        win.set_geometry.assert_not_called()
    for win in windows[:8] + windows[9:]:
        win.maximize.assert_not_called()
    print(None)
