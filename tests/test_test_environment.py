"""Tests for the repository-wide pytest runtime environment."""

import os

from conftest import pytest_sessionstart


def test_pytest_session_start_forces_agent_tts_no_audio(monkeypatch):
    """Pytest must never inherit audio playback enabled from the shell."""
    monkeypatch.setenv("ATTS_NO_AUDIO", "0")

    pytest_sessionstart(None)

    assert os.environ["ATTS_NO_AUDIO"] == "1"


def test_pytest_session_does_not_target_the_launching_desktop(monkeypatch, tmp_path):
    """Keep simulated attaches away from both the terminal and the active window.

    Parameters: monkeypatch - synthetic desktop settings and process doubles; tmp_path - isolated home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from functools import partial
    from subprocess import CompletedProcess
    from unittest.mock import Mock

    import tracker_sessions

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    monkeypatch.delenv("ACC_TEST_X11_DISPLAY", raising=False)
    inherited = {
        "WINDOWID": "234567",
        "KITTY_WINDOW_ID": "18",
        "KITTY_LISTEN_ON": "unix:@example",
        "DISPLAY": ":9999",
        "WAYLAND_DISPLAY": "wayland-example",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/example-bus",
    }
    for key, value in inherited.items():
        monkeypatch.setenv(key, value)
    pytest_sessionstart(None)
    # A missing WINDOWID alone would let xdotool resolve the focused app.
    lookup = partial(
        tracker_sessions.current_window_id,
        which=lambda _: "xdotool",
        run=lambda argv, **_: CompletedProcess(argv, 0, "987654") if os.getenv("DISPLAY")
        else CompletedProcess(argv, 1, ""),
    )
    launch = Mock()
    monkeypatch.setattr(tracker_sessions, "current_window_id", lookup)
    monkeypatch.setattr(tracker_sessions, "default_placement_monitor", lambda _: None)
    monkeypatch.setattr("subprocess.Popen", launch)
    tracker_sessions.place_current_window_for_project("/repo")
    launch.assert_not_called()
    for key, value in inherited.items():
        assert os.getenv(key) != value, key
    monkeypatch.setenv("PATH", os.environ["PATH"])
    tracker_sessions.ensure_gui_session_env()
    assert not os.getenv("DISPLAY")
    assert os.getenv("DBUS_SESSION_BUS_ADDRESS") == "unix:path=/dev/null"
    monkeypatch.setenv("ACC_TEST_X11_DISPLAY", ":199")
    pytest_sessionstart(None)
    assert os.getenv("DISPLAY") == ":199"
    assert not os.getenv("WINDOWID")
    print(None)
