"""test_afk_indicator checks: media scenarios (split from tests/test_afk_indicator.py)."""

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


def test_afk_heading_shows_playing_spotify_track(monkeypatch, tmp_path):
    """Show the playing Spotify song with a musical note in the heading.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_title", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "Example Song", raising=False)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Example Song" in texts, texts
    song = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Example Song")
    assert song.args[1] == 26
    assert not any("LIVE OVERVIEW" in text for text in texts)
    assert any(call.kwargs.get("anchor") == "ne" and ":" in str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    notes = [call for call in canvas.create_oval.call_args_list if call.kwargs.get("tags") == "spotify-note"]
    assert len(notes) == 2 and all(call.args[2] < song.args[0] for call in notes)
    assert any(call.kwargs.get("tags") == "spotify-note" for call in canvas.create_polygon.call_args_list)
    assert "Agent activity" not in texts
    print(None)


def test_spotify_playback_query_accepts_only_playing_song(monkeypatch):
    """Read a playing Spotify title from MPRIS without treating paused media as playing.

    Parameters: monkeypatch - isolated D-Bus subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("afk_spotify_query", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reply = "({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>}>},)"
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    assert module.query_spotify_playback() == "A Song"
    reply = "({'PlaybackStatus': <'Paused'>, 'Metadata': <{'xesam:title': <'A Song'>}>},)"
    assert module.query_spotify_playback() is None
    print(None)


def test_afk_heading_shows_no_song_when_spotify_is_idle(monkeypatch, tmp_path):
    """Show the plain playback empty state when no Spotify song is playing.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_idle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "No song playing" in texts, texts
    assert not any("LIVE OVERVIEW" in text for text in texts)
    assert not any("♫" in text for text in texts)
    assert not any(call.kwargs.get("tags") == "spotify-note" for call in canvas.create_oval.call_args_list)
    print(None)


def test_afk_shows_spotify_artists_and_title_from_mpris(monkeypatch, tmp_path):
    """Display the playing Spotify artists and title with the existing note icon.

    Parameters: monkeypatch - isolated desktop and MPRIS probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_artist", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: module.query_spotify_playback())
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    reply = '''({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'Big Boss Returns'>, 'xesam:artist': <['Metal Gear Solid', 'Guest Artist']>}>},)'''
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Metal Gear Solid, Guest Artist - Big Boss Returns" in texts, texts
    assert len([call for call in canvas.create_oval.call_args_list if call.kwargs.get("tags") == "spotify-note"]) == 2
    print(None)


def test_spotify_artist_metadata_handles_escaping_and_absence(monkeypatch):
    """Preserve quoted artists and fall back to the song when artists are missing.

    Parameters: monkeypatch - isolated MPRIS subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("afk_spotify_artist_edges", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reply = '''({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <["Artist's Name"]>}>},)'''
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    assert module.query_spotify_playback() == "Artist's Name - A Song"
    reply = "({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <[]>}>},)"
    assert module.query_spotify_playback() == "A Song"
    reply = "({'PlaybackStatus': <'Paused'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <['Artist']>}>},)"
    assert module.query_spotify_playback() is None
    reply = r"({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A\n\u00e9'>, 'xesam:artist': <[' Artist ', 'A\x2db']>}>},)"
    assert module.query_spotify_playback() == "Artist, A-b - A\né"
    reply = r"({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'\N{LATIN SMALL LETTER A}'>, 'xesam:artist': <['\N{LATIN SMALL LETTER A}']>}>},)"
    assert module.query_spotify_playback() == "a - a"
    print(None)


def test_spotify_playback_title_throttles_unless_forced(monkeypatch):
    """Query at most once per throttle window in the background; forced calls query synchronously.

    Parameters: monkeypatch - isolated module state and thread spawning.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_spotify_throttle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    started = []
    queries = []

    class FakeThread:
        """Run the refresh target synchronously when constructed."""
        def __init__(self, target, daemon, name):
            """Record the thread and run its target immediately.
            Parameters: self - fake thread; target - refresh callable; daemon - daemon flag; name - thread name.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} target={target} daemon={daemon} name={name}")
            started.append(name)
            target()
            print(None)
        def start(self):
            """Pretend to start the already-run thread.
            Parameters: self - fake thread.
            Returns: None.
            """
            print(f"self={self}")
            print(None)

    def fake_query():
        """Record the query and return a fixed title.

        Parameters: none.
        Returns: the fixed song title.
        """
        print("parameters=none")
        queries.append("q")
        result = "Song A"
        print(result)
        return result
    monkeypatch.setattr(module.threading, "Thread", FakeThread)
    monkeypatch.setattr(module, "query_spotify_playback", fake_query)
    module._spotify_title = "Old Song"
    module._spotify_checked = module.time.monotonic()
    module._spotify_refreshing = False
    assert module.spotify_playback_title() == "Old Song"
    assert queries == [] and started == []
    assert module.spotify_playback_title(force=True) == "Song A"
    assert queries == ["q"] and started == []
    module._spotify_checked = 0.0
    module._spotify_refreshing = False
    module.spotify_playback_title()
    assert started == ["acc-spotify-status"]
    print(None)


def test_manual_show_first_frame_has_current_song(monkeypatch, tmp_path):
    """Show the current song on the very first frame of a manually opened window.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_manual_first_frame", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    titles = []

    def draw(canvas, snapshot, viewport=None):
        """Record the song shown in each drawn frame.

        Parameters: canvas - drawing surface; snapshot - dashboard document; viewport - target pixel size.
        Returns: None.
        """
        print(f"canvas={canvas} snapshot={snapshot} viewport={viewport}")
        titles.append(snapshot.get("spotify_title"))
        print(None)
    monkeypatch.setattr(module, "draw_dashboard", draw)
    monkeypatch.setattr(module, "query_spotify_playback", lambda: "Artist - Song")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_frames():
        """Draw two more frames after the opening one.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_frames
    module.watch(manual=True)
    assert titles == ["Artist - Song"] * 3, titles
    print(None)


def test_watch_polls_spotify_continuously_and_forces_on_media(monkeypatch, tmp_path):
    """Parse the song on every background tick and immediately when a media key arrives.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_background", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    forces = []

    def record_title(force=False):
        """Record each background poll and its force flag.

        Parameters: force - whether an immediate refresh was requested.
        Returns: None.
        """
        print(f"force={force}")
        forces.append(force)
        print(None)
        return None
    monkeypatch.setattr(module, "spotify_playback_title", record_title)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_ticks():
        """Run three polls after the initial tick, delivering a media key before the middle one.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert forces == [False, False, True, False], forces
    assert window.deiconify.call_count == 0
    print(None)


def test_opening_afk_window_forces_spotify_refresh(monkeypatch, tmp_path):
    """Force one immediate song query on the frame that opens the window.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_open", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    idle = iter([30000, 30000])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    forces = []

    def record_title(force=False):
        """Record each poll and its force flag.

        Parameters: force - whether an immediate refresh was requested.
        Returns: None.
        """
        print(f"force={force}")
        forces.append(force)
        print(None)
        return None
    monkeypatch.setattr(module, "spotify_playback_title", record_title)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_ticks():
        """Run one more poll after the window opened.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert forces == [False, True, False, False], forces
    assert window.deiconify.call_count == 1
    print(None)
