"""test_afk_indicator checks: visibility scenarios (split from tests/test_afk_indicator.py)."""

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


def test_idle_window_appears_and_hides(monkeypatch, tmp_path, capsys):
    """Show and hide the indicator as desktop idle time changes.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state; capsys - captured output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("acc_afk_indicator", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    events = []
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10, "private_setting": "DO_NOT_EXPOSE"}))
    idle = iter([11000, 500])

    class Window:
        """Minimal window exercising the public watcher."""
        def __init__(self):
            """Create a test window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={object.__repr__(self)}")
            self.calls = 0
            print(None)
        def overrideredirect(self, value):
            """Keep the display independent of window-manager placement.
            Parameters: self - window instance; value - override flag.
            Returns: None.
            """
            print(f"self={self} value={value}")
            print(None)
        def geometry(self, value):
            """Place the window on the chosen monitor.
            Parameters: self - window; value - geometry string.
            Returns: None.
            """
            print(f"self={self} value={value}")
            events.append(("geometry", value))
            print(None)
        def attributes(self, name, value):
            """Configure the window.
            Parameters: self - window; name - attribute; value - attribute value.
            Returns: None.
            """
            print(f"self={self} name={name} value={value}")
            events.append((name, value))
            print(None)
        def lift(self):
            """Raise the idle overlay above other windows.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            print(None)
        def withdraw(self):
            """Hide the window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            events.append("hide")
            print(None)
        def deiconify(self):
            """Show the window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            events.append("show")
            print(None)
        def after(self, delay, callback):
            """Run the next simulated polling tick.
            Parameters: self - window; delay - milliseconds; callback - tick.
            Returns: None.
            """
            print(f"self={self} delay={delay} callback={callback}")
            self.calls += 1
            if self.calls < 2:
                callback()
            print(None)
        def update_idletasks(self):
            """Lay out the test window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            print(None)
        def mainloop(self):
            """Finish the simulated event loop.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            print(None)
    class Label:
        """Minimal status label."""
        def __init__(self, *args, **kwargs):
            """Create the test label.
            Parameters: self - label; args - positional values; kwargs - options.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} args={args} kwargs={kwargs}")
            print(None)
        def pack(self, **kwargs):
            """Pack the label.
            Parameters: self - label instance; kwargs - packing options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            print(None)
        def config(self, **kwargs):
            """Update the label.
            Parameters: self - label instance; kwargs - options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            print(None)
        def configure(self, **kwargs):
            """Update the label through the Canvas-style alias.
            Parameters: self - label instance; kwargs - options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            self.config(**kwargs)
            print(None)
        def bind(self, sequence, handler):
            """Accept event bindings from the watcher.
            Parameters: self - label instance; sequence - event pattern; handler - callback.
            Returns: None.
            """
            print(f"self={self} sequence={sequence} handler={handler}")
            print(None)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=Window, Canvas=Label))
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "primary_geometry", lambda: "3840x2160+0+2160")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    module.watch()
    assert events == ["hide", ("-topmost", True), ("geometry", "3456x1944+192+2268"), "show", ("-alpha", 0.8), "hide"]
    assert "DO_NOT_EXPOSE" not in capsys.readouterr().out
    print(None)


def test_status_contains_published_context(tmp_path):
    """Include project, kind and activity alongside each agent's phase.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "project_path": "/work/project", "last_activity_ago": "2m"}]}))
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "acc-one: RUNNING · codex · /work/project · 2m" in result.stdout
    print(None)


def test_watcher_tracks_primary_monitor_changes(monkeypatch, tmp_path):
    """Reposition the visible display when the primary monitor changes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock, call
    spec = importlib.util.spec_from_file_location("afk_primary", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window, canvas = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    ticks = []
    def next_tick(delay, callback):
        """Run one further simulated poll.

        Parameters: delay - poll interval; callback - scheduled poll.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        ticks.append(delay)
        if len(ticks) == 1:
            callback()
        print(None)
    window.after.side_effect = next_tick
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monitors = iter(["1920x1080+0+0", "1280x1024+1920+0"])
    monkeypatch.setattr(module, "primary_geometry", lambda: next(monitors))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    window.overrideredirect.assert_called_once_with(True)
    assert window.lift.call_count >= 2
    assert call("1152x922+1984+51") in window.geometry.call_args_list
    print(None)


def test_visibility_follows_running_agents_while_idle(monkeypatch, tmp_path):
    """Show only while idle and an agent is running, hiding when either changes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_active_visibility", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    window, canvas = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    readings = iter([400000, 400000, 400000, 400000, 0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(readings))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    states = iter(["RUNNING", "DONE", "RUNNING", "RUNNING"])
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"DONE", "tmux_name":"agent"}]}))
    def next_tick(delay, callback):
        """Apply the next session state and execute its scheduled poll.

        Parameters: delay - timer interval; callback - next poll.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        phase = next(states, None)
        if phase is not None:
            (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":phase, "tmux_name":"agent"}]}))
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    assert window.deiconify.call_count == 2
    assert window.withdraw.call_count == 3
    print(None)


def test_missing_or_invalid_status_keeps_window_hidden(monkeypatch, tmp_path):
    """Fail closed when no usable agent status snapshot exists.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_missing_status", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    (tmp_path / "agent_status_snapshot.json").write_text("{invalid")
    module.watch()
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": []}))
    module.watch()
    window.deiconify.assert_not_called()
    print(None)


def test_grabbed_input_resets_idle_until_timeout(monkeypatch, tmp_path):
    """Keep the watcher hidden during captured input and show after inactivity.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_grabbed_input", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 30000)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    times = iter([0, 5, 12, 21, 32])
    now = [next(times)]
    monkeypatch.setattr(__import__("time"), "monotonic", lambda: now[0])
    def next_tick(delay, callback):
        """Send captured user events and advance the watcher clock.

        Parameters: delay - timer interval; callback - next polling callback.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        moment = next(times, None)
        if moment is not None:
            now[0] = moment
            if moment in (5, 12, 21):
                with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                    sender.sendto(b"activity", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    assert window.deiconify.call_count == 2
    assert window.withdraw.call_count == 2
    print(None)


def test_media_activity_does_not_hide_visible_indicator(monkeypatch, tmp_path):
    """Keep the display visible across media input and hide it for normal input.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_regression", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    idle = [30000]
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def run_ticks():
        """Deliver media then ordinary activity between watcher polls.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        for message, expected in ((b"media", 1), (b"activity", 2)):
            idle[0] = 0
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.sendto(message, "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
            callbacks.pop(0)()
            assert window.withdraw.call_count == expected, message
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert window.deiconify.call_count == 1
    print(None)


def test_media_arriving_during_idle_query_keeps_window_visible(monkeypatch, tmp_path):
    """Keep the indicator visible when media arrives during the GNOME query.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_race", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    calls = []
    def idle_query():
        """Deliver media while the second desktop idle query is in progress.

        Parameters: none.
        Returns: desktop idle milliseconds.
        """
        print("parameters=none")
        calls.append(None)
        if len(calls) == 2:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        result = 30000 if len(calls) == 1 else 0
        print(result)
        return result
    monkeypatch.setattr(module, "idle_milliseconds", idle_query)
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    window.mainloop.side_effect = lambda: callbacks.pop(0)()
    module.watch()
    assert window.withdraw.call_count == 1
    print(None)


def test_delayed_media_notification_does_not_flash_display(monkeypatch, tmp_path):
    """Keep the display visible if the media report follows the idle reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_delayed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    values = iter([30000, 0, 250])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(values))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Deliver media just after the watcher sees the idle reset.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_mouse_wakes_after_media_that_did_not_reset_desktop(monkeypatch, tmp_path):
    """Do not mistake later ordinary desktop activity for a media reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_then_mouse", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = [100.0]
    idle = [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Send media without an idle reset, then simulate mouse activity.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        now[0] += 1.0
        idle[0] = 0
        callbacks.pop(0)()
        if window.withdraw.call_count == 1:
            now[0] += 0.35
            idle[0] = 350
            callbacks.pop(0)()
        assert window.withdraw.call_count == 2
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_media_timestamp_matches_idle_reset_after_poll_delay(monkeypatch, tmp_path):
    """Preserve the display when a media event precedes the next poll.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_timestamp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [99.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Send a timestamped media event one second before the next poll.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media:100.0", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        now[0], idle[0] = 101.0, 1000
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        if callbacks:
            now[0], idle[0] = 101.35, 1350
            callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_standalone_desktop_media_does_not_dismiss(monkeypatch, tmp_path):
    """Keep the indicator visible using its own desktop media observer.

    Parameters: monkeypatch - isolated desktop and observer; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_standalone_media", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, monitor = MagicMock(), MagicMock()
    monitor.drain.side_effect = [set(), {b"media:100.0"}]
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: monitor)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [99.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Run the next poll after a desktop media event.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        now[0], idle[0] = 101.0, 1000
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    monitor.close.assert_called_once()
    print(None)


def test_desktop_media_monitor_uses_raw_event_time(monkeypatch):
    """Preserve the raw event time when the watcher drains it later.

    Parameters: monkeypatch - isolated clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_time", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read_fd, write_fd = os.pipe()
    process = MagicMock()
    process.stdout.fileno.return_value = read_fd
    monkeypatch.setattr(module.time, "monotonic", lambda: 100.0)
    monitor = module.DesktopMediaMonitor(process, {172})
    try:
        os.write(write_fd, b"EVENT type 13 (RawKeyPress)\n    time: 99000\n    detail: 172\n")
        assert monitor.drain() == {b"media:99.000000"}
    finally:
        os.close(read_fd)
        os.close(write_fd)
    print(None)


def test_desktop_observer_selects_master_keyboard(monkeypatch):
    """Start XInput with a device so it actually subscribes to events.

    Parameters: monkeypatch - isolated X11 commands.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_command", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    popen = MagicMock(return_value=process)
    monitor = MagicMock()
    monkeypatch.setattr(module.subprocess, "check_output", lambda *args, **kwargs: "keycode 172 = XF86AudioPlay")
    monkeypatch.setattr(module.subprocess, "Popen", popen)
    monkeypatch.setattr(module, "DesktopMediaMonitor", lambda *args: monitor)
    assert module.start_desktop_media_monitor() is monitor
    assert popen.call_args.args[0] == ["stdbuf", "-oL", "xinput", "test-xi2", "--root", "Virtual core keyboard"]
    print(None)


def test_desktop_media_drain_is_bounded_under_continuous_input(monkeypatch):
    """Return to the GUI promptly even if the raw input stream stays busy.

    Parameters: monkeypatch - isolated input stream.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_busy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    process.stdout.fileno.return_value = 123
    monkeypatch.setattr(module.os, "set_blocking", lambda *args: None)
    calls = []
    def read_chunk(fd, count):
        """Simulate a stream that stays readable across many reads.

        Parameters: fd - stream descriptor; count - maximum bytes.
        Returns: a raw-event fragment.
        """
        print(f"fd={fd} count={count}")
        calls.append(None)
        if len(calls) > 10:
            raise BlockingIOError()
        result = b"EVENT type 17 (RawMotion)\n"
        print(result)
        return result
    monkeypatch.setattr(module.os, "read", read_chunk)
    monitor = module.DesktopMediaMonitor(process, {172})
    assert monitor.drain() == set()
    assert len(calls) <= 4
    print(None)


def test_desktop_media_monitor_limits_incomplete_line(monkeypatch):
    """Bound memory if the XInput stream never terminates a line.

    Parameters: monkeypatch - isolated input stream.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_unterminated", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    process.stdout.fileno.return_value = 123
    monkeypatch.setattr(module.os, "set_blocking", lambda *args: None)
    chunks = iter([b"x" * 65536, b"x" * 65536, b"x" * 65536, b"x" * 65536])
    monkeypatch.setattr(module.os, "read", lambda *args: next(chunks))
    monitor = module.DesktopMediaMonitor(process, {172})
    assert monitor.drain() == set()
    assert len(monitor.buffer) <= 65536
    print(None)


def test_stale_delayed_media_does_not_mask_mouse_wake(monkeypatch, tmp_path):
    """Reject an old media report when resolving a newer idle reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_stale_delayed_media", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, monitor = MagicMock(), MagicMock()
    monitor.drain.side_effect = [set(), set(), {b"media:99.0"}]
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: monitor)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [100.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Resolve an idle reset with an older, unrelated media event.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        now[0], idle[0] = 101.0, 0
        callbacks.pop(0)()
        now[0], idle[0] = 101.35, 350
        callbacks.pop(0)()
        assert window.withdraw.call_count == 2
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


@pytest.mark.parametrize(
    "outcome",
    ["lost_mode", "healthy", "self_recovered", "different_monitor", "still_disconnected", "stale_serial",
     "unchanged", "rotated", "second_disconnect"],
)
def test_afk_wake_restores_reconnected_primary(monkeypatch, tmp_path, outcome):
    """Replay the X11 wake where the Samsung reconnects without its scanout mode.

    Parameters: monkeypatch - desktop and clock stand-ins; tmp_path - isolated tracker state; outcome - post-wake connection and mode sequence.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} outcome={outcome}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_wake")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = _ManualWindow()
    ticks, power, applied = [], [], []
    window_calls = []
    snapshot = '{"42": [101, "kitty", [3900, 100, 800, 600]]}'
    elapsed = 0
    idle = 10_000
    main = ["DP-4", "SAM", "Odyssey G70B", "samsung"]
    other = ["HDMI-0", "SAM", "LU28R55", "side"]
    main_mode, other_mode = "3840x2160@120.000", "3840x2160@60.000"
    main_enabled = [main, [[main_mode, 3840, 2160, 120.0, 1.0, [1.0], {"is-current": {"type": "b", "data": True}}]], {}]
    main_inactive = [main, [[main_mode, 3840, 2160, 120.0, 1.0, [1.0], {}]], {}]
    other_enabled = [other, [[other_mode, 3840, 2160, 60.0, 1.0, [1.0], {"is-current": {"type": "b", "data": True}}]], {}]
    main_layout = [0, 0, 1.0, 0, True, [main], {}]
    other_layout = [3840, 0, 1.0, 3, False, [other], {}]
    other_only_layout = [0, 0, 1.0, 0, True, [other], {}]
    layout_properties = {"layout-mode": {"type": "u", "data": 2}}

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module.time, "monotonic", lambda: float(elapsed))
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))

    def get_display_state(argv, **kwargs):
        """Return the cache state the display server would report at this time.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: typed Mutter reply as a JSON string.
        """
        print(f"argv={argv} kwargs={kwargs}")
        assert argv[0] == "busctl" and argv[-1] == "GetCurrentState", argv
        if elapsed == 0:
            assert power == [], power
            serial, monitors, layout = 20, [main_enabled, other_enabled], [main_layout, other_layout]
        elif outcome in ("unchanged", "rotated", "second_disconnect"):
            serial = 20 if outcome == "unchanged" else 24
            monitors, layout = [main_enabled, other_enabled], [main_layout, other_layout]
            if outcome == "rotated":
                layout = [main_layout, [3840, 0, 1.0, 0, False, [other], {}]]
            if outcome == "second_disconnect" and elapsed >= 7:
                serial = 26
                if elapsed == 7:
                    serial, monitors, layout = 25, [other_enabled], [other_only_layout]
        elif (outcome == "healthy"
              or (outcome == "self_recovered" and elapsed >= 4)
              or len(applied) > (outcome == "stale_serial")):
            serial, monitors, layout = 24, [main_enabled, other_enabled], [main_layout, other_layout]
        elif elapsed <= 2 or outcome == "still_disconnected":
            serial, monitors, layout = 21, [other_enabled], [other_only_layout]
        else:
            reconnected = main_inactive
            if outcome == "different_monitor":
                reconnected = [[*main[:3], "replacement"], main_inactive[1], {}]
            serial = 23 if outcome == "stale_serial" and applied else 22
            monitors, layout = [reconnected, other_enabled], [other_only_layout]
        result = json.dumps({
            "type": "ua((ssss)a(siiddada{sv})a{sv})a(iiduba(ssss)a{sv})a{sv}",
            "data": [serial, monitors, layout, layout_properties],
        })
        print(result)
        return result

    def execute(argv, **kwargs):
        """Capture DPMS or a temporary Mutter configuration request.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: successful simulated subprocess result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if str(argv[-1]).endswith("afk_windows.py"):
            window_calls.append((elapsed, kwargs["input"]))
            return_value = subprocess.CompletedProcess(argv, 0, snapshot, "")
            print(return_value)
            return return_value
        if argv[:3] == ["xset", "dpms", "force"]:
            power.append(argv[3])
        else:
            assert argv[0] == "busctl" and "ApplyMonitorsConfig" in argv, argv
            applied.append((elapsed, argv[argv.index("ApplyMonitorsConfig") + 1:]))
            if outcome == "stale_serial" and len(applied) == 1:
                raise subprocess.CalledProcessError(1, argv, stderr="The requested configuration is stale")
        result = subprocess.CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    def run_ticks():
        """Advance through one idle period and a delayed return of the primary.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal elapsed, idle
        for elapsed in range(1, 13):
            idle = 100
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module.subprocess, "check_output", get_display_state)
    monkeypatch.setattr(module.subprocess, "run", execute)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()

    assert power == ["off", "on"], power
    assert window_calls[:1] == [(0, "")], window_calls
    if outcome == "second_disconnect":
        assert window_calls == [(0, ""), (2, snapshot), (9, snapshot)]
    elif outcome in ("still_disconnected", "different_monitor", "unchanged", "rotated"):
        assert len(window_calls) == 1, window_calls
    else:
        assert len(window_calls) == 2, window_calls
        restored_at, data = window_calls[1]
        assert data == snapshot and restored_at >= 2, window_calls
        if applied:
            assert restored_at >= applied[-1][0] + 2, window_calls
        if outcome == "self_recovered":
            assert restored_at >= 5, window_calls
    expected_serials = {"lost_mode": ["22"], "stale_serial": ["22", "23"]}.get(outcome, [])
    assert [command[1] for _, command in applied] == expected_serials, applied
    for elapsed_at_apply, command in applied:
        assert elapsed_at_apply >= 4, applied
        assert command[0] == "uua(iiduba(ssa{sv}))a{sv}", command
        assert command[2:] == [
            "1", "2",
            "0", "0", "1.0", "0", "true", "1", "DP-4", main_mode, "0",
            "3840", "0", "1.0", "3", "false", "1", "HDMI-0", other_mode, "0", "0",
        ], command
    print(None)
