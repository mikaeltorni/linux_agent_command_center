"""test_afk_indicator checks: hotkey scenarios (split from tests/test_afk_indicator.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


def test_status_hotkey_reuses_preloaded_watcher(monkeypatch, tmp_path):
    """Toggle the prepared frame through the installed launcher and dismiss on focus loss.

    Parameters: monkeypatch - isolated desktop adapters, tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import socket
    import time
    from types import SimpleNamespace
    from unittest.mock import patch

    monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", "10")
    module = _load_afk_module("afk_resident")
    window, canvas = _ManualWindow(), _ManualCanvas()
    monkeypatch.setattr(module, "TkCanvas", _ManualCanvas)
    monkeypatch.setattr(module, "enable_smooth_text", lambda canvas: None)
    frames, handlers, timers = [], [], []
    window.createfilehandler = lambda *args: handlers.append(args)
    window.deletefilehandler = lambda *args: None
    window.after = lambda delay, callback: timers.append((delay, callback))
    monkeypatch.setattr(module.tk, "Tk", lambda: window)
    monkeypatch.setattr(module.tk, "Canvas", lambda *a, **k: canvas)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda **kw: "Song")
    monkeypatch.setattr(module, "draw_dashboard", lambda _, snapshot, size: frames.append(snapshot))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    state = tmp_path / "agent_status_snapshot.json"
    state.write_text('{"entries":[{"tmux_name":"acc-one","phase":"RUNNING"}]}')
    launcher = _status_launcher()

    def exercise():
        """Send hotkey requests between timer ticks and check mapping without redraws.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        assert "show" not in window.events
        assert frames and frames[-1]["entries"][0]["tmux_name"] == "acc-one"
        assert frames[-1]["spotify_title"] == "Song"
        (source, mask, callback), = handlers
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.sendto(b"toggle-extra", source.getsockname())
            callback(source, mask)
        assert "show" not in window.events
        for expected in ("show", "hide", "show"):
            before = len(window.events)
            subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
            callback(source, mask)
            assert expected in window.events[before:]
            assert len(frames) == 1
        assert window.focused and ("-alpha", 0.95) in window.events
        state.write_text('{"entries":[]}')
        timers.pop(0)[1]()
        deadline = time.monotonic() + 2
        while len(frames) == 1 and time.monotonic() < deadline:
            delay, refresh = min(timers)
            timers.remove((delay, refresh))
            time.sleep(delay / 1000)
            refresh()
        assert frames[-1]["entries"] == [] and window.events.count("hide") == 2
        window.handlers["<FocusOut>"](None)
        assert window.events[-1] == "hide" and not window.destroyed
        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
        callback(source, mask)
        assert window.events[-2:] == ["focus_force", ("overrideredirect", True)]
        canvas._afk_card_regions = [(0, 0, 20, 20, {"note_id": "note-42"})]
        with patch.object(module.subprocess, "Popen") as spawn:
            canvas.handlers["<Button-1>"](SimpleNamespace(x=10, y=10))
            assert spawn.call_args.args[0][1:] == ["--note-id", "note-42"]
        assert window.events[-1] == "hide" and not window.destroyed

        # A dashboard already mapped by the idle timer must also toggle off.
        state.write_text('{"entries":[{"tmux_name":"acc-one","phase":"RUNNING"}]}')
        monkeypatch.setattr(module, "idle_milliseconds", lambda: 60000)
        now = time.monotonic()
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now + 60))
        timers.pop(0)[1]()
        assert window.events[-1] == ("-alpha", 0.8)
        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
        callback(source, mask)
        assert window.events[-1] == "hide"
        print(None)

    window.mainloop = exercise
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    module.main()
    print(None)


def test_hotkey_takes_and_releases_real_x11_focus(monkeypatch, tmp_path):
    """Verify click-away dismissal on an isolated X server with another focused window.

    Parameters: monkeypatch - desktop and tracker isolation, tmp_path - private runtime.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import ctypes
    import shutil
    import time
    import tkinter as tk

    if not shutil.which("Xvfb") or not shutil.which("xdotool"):
        pytest.skip("Xvfb and xdotool are required for isolated focus changes")
    module = _load_afk_module("afk_real_focus")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda **kw: None)
    launcher = _status_launcher()
    with subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp"], stdout=subprocess.PIPE) as server:
        try:
            display = server.stdout.readline().decode().strip()
            assert display.isdigit()
            monkeypatch.setenv("DISPLAY", ":" + display)
            root = tk.Tk()
            root.withdraw()
            other = tk.Tk()
            other.update()
            focus = ["xdotool", "windowfocus", str(other.winfo_id())]
            subprocess.run(focus, check=True)
            root.update()
            monkeypatch.setattr(module.tk, "Tk", lambda: root)

            def exercise():
                """Open the resident dashboard then move X focus away.

                Parameters: none.
                Returns: None.
                """
                print("parameters=none")
                subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                root.update()
                assert root.winfo_viewable()
                for during_grab in (True, False):
                    # Simulate the desktop's shortcut grab on our private X server.
                    x11 = ctypes.CDLL("libX11.so.6")
                    x11.XOpenDisplay.restype = ctypes.c_void_p
                    connection = ctypes.c_void_p(x11.XOpenDisplay(None))
                    assert connection
                    try:
                        assert x11.XGrabKeyboard(connection, other.winfo_id(), False, 1, 1, 0) == 0
                        root.update()
                        assert root.winfo_viewable(), "temporary shortcut grab hid the dashboard"
                        if during_grab:
                            subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                            root.update()
                        x11.XUngrabKeyboard(connection, 0)
                        x11.XSync(connection, False)
                        root.update()
                    finally:
                        x11.XCloseDisplay(connection)
                    if not during_grab:
                        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                        root.update()
                    assert not root.winfo_viewable(), "shortcut reopened the dashboard"
                    subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                    root.update()
                    assert root.winfo_viewable()
                subprocess.run(focus, check=True)
                deadline = time.monotonic() + 0.5
                while root.winfo_viewable() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.005)
                assert not root.winfo_viewable()
                assert root.winfo_exists()
                print(None)

            root.mainloop = exercise
            try:
                module.watch()
            finally:
                other.destroy()
                root.destroy()
        finally:
            server.terminate()
    print(None)
