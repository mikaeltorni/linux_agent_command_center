"""test_afk_indicator checks: manual scenarios (split from tests/test_afk_indicator.py)."""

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
    _install_fake_mute_command,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


def test_manual_show_opens_without_idle_until_clicked_away(monkeypatch, tmp_path):
    """Open the status window immediately without stealing focus and close it on an outside click.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_show")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    outside_callbacks = []
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "watch_outside_click", lambda win, cnv, dismiss: outside_callbacks.append(dismiss) or (lambda: None), raising=False)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch(manual=True)
    assert "show" in window.events, window.events
    assert ("-alpha", 0.95) in window.events, window.events
    assert not window.focused and "focus_force" not in window.events, window.events
    assert ("overrideredirect", False) not in window.events, window.events
    assert "<FocusOut>" not in window.handlers and "<Button-1>" in canvas.handlers
    assert not window.destroyed
    assert len(outside_callbacks) == 1
    outside_callbacks[0]()
    assert window.destroyed and "destroy" in window.events
    print(None)


@pytest.mark.parametrize("have_primary", [True, False])
def test_manual_show_maps_a_readable_first_frame(monkeypatch, tmp_path, have_primary):
    """Render a correctly sized first frame without waiting on idle-monitor setup.

    Parameters: monkeypatch - isolated desktop patches; tmp_path - isolated tracker state; have_primary - whether X11 reports a primary monitor.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} have_primary={have_primary}")
    import tkinter as tk

    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    module = _load_afk_module("acc_afk_first_frame")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--show"])
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "title": "Readable agent"},
    ]}))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1600x900+0+0" if have_primary else None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    desktop_calls = []
    monkeypatch.setattr(module, "activity_socket", lambda: desktop_calls.append("activity"))
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: desktop_calls.append("media"))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: desktop_calls.append("idle"))
    monkeypatch.setattr(module, "read_afk_timeout", lambda path: desktop_calls.append("timeout"))
    first_frames = []
    deiconify = tk.Tk.deiconify

    def record_first_frame(window):
        """Record the drawn header and a card at the first map request.

        Parameters: window - real Tk root about to be mapped.
        Returns: None.
        """
        print(f"window={window}")
        canvas, = window.winfo_children()
        width = 1600 if have_primary else window.winfo_screenwidth()
        height = 900 if have_primary else window.winfo_screenheight()
        expected_size = (round(width * 0.9), round(height * 0.9))
        accent = next(
            item for item in canvas.find_all()
            if canvas.type(item) == "rectangle" and canvas.itemcget(item, "fill") == "#5ee5af"
            and canvas.coords(item)[:2] == [0, 0]
        )
        top_line = canvas.coords(accent)
        title_sizes = [size for text, size, _, _ in canvas._afk_text_cache if text == "Readable agent"]
        deiconify(window)
        window.update_idletasks()
        actual_size = (canvas.winfo_width(), canvas.winfo_height())
        first_frames.append((top_line, title_sizes, actual_size, expected_size))
        print(None)

    monkeypatch.setattr(tk.Tk, "deiconify", record_first_frame)
    monkeypatch.setattr(tk.Tk, "mainloop", lambda window: window.destroy())
    module.main()
    (top_line, title_sizes, actual_size, expected_size), = first_frames
    assert top_line == [0, 0, expected_size[0], 7]
    assert title_sizes and min(title_sizes) >= 16
    assert actual_size == expected_size
    assert desktop_calls == []
    print(None)


def test_manual_card_click_focuses_agent_like_taskbar(monkeypatch, tmp_path):
    """Clicking an agent card focuses its window and closes the manual window.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_click")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    row = {"note_id": "note-42", "tmux_name": "acc-one", "phase": "RUNNING"}
    regions = [(0, 200, 400, 355, row)]
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda c, *_: setattr(c, "_afk_card_regions", regions) or regions)
    spawned = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [row]}))
    module.watch(manual=True)
    handler = canvas.handlers["<Button-1>"]
    handler(SimpleNamespace(x=1500, y=800))
    assert spawned == [] and not window.destroyed
    handler(SimpleNamespace(x=200, y=250))
    assert len(spawned) == 1 and spawned[0][1:] == ["--note-id", "note-42"], spawned
    assert "acc-window-select" in spawned[0][0]
    assert window.destroyed
    print(None)


def test_watch_mode_still_hides_on_activity_and_keeps_cards_clickable(monkeypatch, tmp_path):
    """Idle watch mode keeps its hide-on-activity behavior with click bindings present.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_watch_click")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    row = {"note_id": "note-7", "tmux_name": "acc-one", "phase": "RUNNING"}
    regions = [(0, 200, 400, 355, row)]
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    idle = iter([400000, 400000, 500])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda c, *_: setattr(c, "_afk_card_regions", regions) or regions)
    spawned = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [row]}))
    module.watch()
    assert "show" in window.events and "hide" in window.events, window.events
    assert ("-alpha", 0.8) in window.events, window.events
    assert "<FocusOut>" not in window.handlers
    assert "<Button-1>" in canvas.handlers
    assert not window.focused
    canvas.handlers["<Button-1>"](SimpleNamespace(x=200, y=250))
    assert len(spawned) == 1 and spawned[0][1:] == ["--note-id", "note-7"], spawned
    assert not window.destroyed
    print(None)


def test_manual_show_uses_a_slightly_different_background(monkeypatch, tmp_path):
    """Open the dashboard manually (Super+F / --show) with a slightly shifted background color.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_bg")
    assert module.DASHBOARD_BG_MANUAL != module.DASHBOARD_BG

    def channels(color):
        """Split a #rrggbb color into its channels.

        Parameters: color - hex color string.
        Returns: (r, g, b) integer tuple.
        """
        print(f"color={color}")
        result = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
        print(result)
        return result

    base_r, base_g, base_b = channels(module.DASHBOARD_BG)
    manual_r, manual_g, manual_b = channels(module.DASHBOARD_BG_MANUAL)
    assert base_b > base_g, "automatic base stays blue-dominant"
    assert manual_g > manual_b, "manual open reads green-ish"
    assert manual_g - base_g > manual_b - base_b, "the green channel shifts the most"
    window = _ManualWindow()
    canvas, created, make_canvas = _bg_canvas_spy()
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=make_canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch(manual=True)
    assert created["kwargs"].get("bg") == module.DASHBOARD_BG_MANUAL, created
    assert canvas._afk_bg == module.DASHBOARD_BG_MANUAL
    assert {"bg": module.DASHBOARD_BG_MANUAL} in canvas.configured
    print(None)


def test_automatic_idle_show_keeps_the_base_background(monkeypatch, tmp_path):
    """Keep the base background when the dashboard appears automatically after the idle delay.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_auto_bg")
    window = _ManualWindow()
    canvas, created, make_canvas = _bg_canvas_spy()
    idle = iter([11000, 500, 500])
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=make_canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch()
    assert "show" in window.events, window.events
    assert created["kwargs"].get("bg") == module.DASHBOARD_BG, created
    assert canvas._afk_bg == module.DASHBOARD_BG
    assert {"bg": module.DASHBOARD_BG} in canvas.configured
    assert {"bg": module.DASHBOARD_BG_MANUAL} not in canvas.configured
    print(None)


def test_draw_dashboard_paints_the_manual_background_when_requested(monkeypatch):
    """Use the canvas's manual background for the header, pinned section and footer rects.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_manual_paint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    rows = [{"phase": "RUNNING", "workspace": 1, "title": "Task one"}]
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    canvas.__dict__["_afk_bg"] = module.DASHBOARD_BG_MANUAL
    module.draw_dashboard(canvas, {"entries": rows})
    fills = [call.kwargs.get("fill") for call in canvas.create_rectangle.call_args_list]
    assert module.DASHBOARD_BG_MANUAL in fills, fills
    assert module.DASHBOARD_BG not in fills, fills
    print(None)


@pytest.mark.parametrize(
    "configured_delay,expected_delay",
    [(None, 60), ("15", 15), ("bad", 60), ("0", 60), ("-2", 60)],
)
def test_afk_screensaver_delay_is_independent_of_standby(monkeypatch, tmp_path, configured_delay, expected_delay):
    """Open and dismiss the status dashboard independently of monitor power.

    Parameters: monkeypatch - simulated graphical session; tmp_path - isolated tracker state;
        configured_delay - optional environment value; expected_delay - dashboard threshold in seconds.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} configured_delay={configured_delay} expected_delay={expected_delay}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_screensaver_delay")
    window = _ManualWindow()
    ticks, power = [], []
    idle = 0
    boundary = expected_delay * 1000
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    if configured_delay is None:
        monkeypatch.delenv("ACC_AFK_SCREENSAVER_SECONDS", raising=False)
    else:
        monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", configured_delay)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "default_audio_sink_muted", lambda: False)
    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module, "set_x11_display_power", lambda awake: power.append((idle, awake)) or True)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({
        "afk_timeout_seconds": 10800,
        "afk_muted_timeout_seconds": 300,
    }))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({
        "entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}],
    }))

    def run_ticks():
        """Check the dashboard and power state after each sampled idle period.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle
        for idle, visible, power_count in (
            (boundary - 1, False, 0), (boundary, True, 0), (0, False, 0),
            (boundary, True, 0), (10_800_000, False, 1), (200, False, 2),
        ):
            ticks.pop(0)()
            visibility = [event for event in window.events if event in ("show", "hide")]
            assert visibility[-1] == ("show" if visible else "hide"), (idle, window.events)
            assert len(power) == power_count, (idle, power)
        print(None)

    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert power == [(10_800_000, False), (200, True)], power
    print(None)


@pytest.mark.parametrize(
    "mode,session_type,running,power_available,expected_commands,expected_show",
    [
        ("--watch", "x11", False, True, [(10000, "off"), (400, "on"), (10100, "off"), (10100, "on")], False),
        ("--watch", "x11", True, True, [(10000, "off"), (400, "on"), (10100, "off"), (10100, "on")], False),
        ("--watch", "x11", True, False, [(10000, "off"), (10100, "off")], True),
        ("--watch", "wayland", True, True, [], True),
        ("--show", "x11", True, True, [], True),
    ],
)
def test_afk_display_standby(
    monkeypatch, tmp_path, mode, session_type, running, power_available, expected_commands, expected_show,
):
    """Exercise the CLI through two idle periods, a lost reading, and a wake.

    Parameters: monkeypatch - simulated graphical session; tmp_path - isolated tracker state; mode - CLI flag;
        session_type - desktop backend; running - whether an agent is running; power_available - DPMS request result;
        expected_commands - idle sample and DPMS mode for each request; expected_show - whether the dashboard appears.
    Returns: None.
    """
    print(
        f"monkeypatch={monkeypatch} tmp_path={tmp_path} mode={mode} session_type={session_type} "
        f"running={running} power_available={power_available} expected_commands={expected_commands} "
        f"expected_show={expected_show}"
    )
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_display_standby")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    idle = 9999
    ticks = []
    requests = []
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), mode])
    monkeypatch.setenv("XDG_SESSION_TYPE", session_type)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    entries = [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}] if running else []
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": entries}))

    def run_power_command(argv, **kwargs):
        """Record a power request without contacting X11.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: the simulated process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[-1] == "describe":
            result = subprocess.CompletedProcess(argv, 0, "")
            print(result)
            return result
        assert argv[:3] == ["xset", "dpms", "force"], argv
        requests.append((idle, argv[3]))
        result = subprocess.CompletedProcess(argv, 0 if power_available else 1)
        if kwargs.get("check"):
            result.check_returncode()
        print(result)
        return result

    def run_ticks():
        """Replay the watcher callback at the configured idle samples.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle
        for idle in (10000, 11000, None, 400, 7100, 10100):
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module.subprocess, "run", run_power_command)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert requests == expected_commands, requests
    assert ("show" in window.events) is expected_show, window.events
    print(None)


def test_afk_watch_uses_current_output_mute_delay(monkeypatch, tmp_path):
    """Exercise exact idle boundaries while changing the default output mute state.

    Parameters: monkeypatch - simulated graphical session and audio output; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_audio_policy")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = _ManualWindow()
    ticks, power = [], []
    idle, muted = 299999, True
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({
        "afk_timeout_seconds": 10800,
        "afk_muted_timeout_seconds": 300,
    }))

    commands = tmp_path / "bin"
    commands.mkdir()
    state = tmp_path / "mute-state"
    _install_fake_mute_command(commands, state)
    monkeypatch.setenv("PATH", f"{commands}:/usr/bin:/bin")
    real_run = subprocess.run

    def execute(argv, **kwargs):
        """Record X11 power requests without changing the live desktop.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: a successful simulated process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[-1] == "describe":
            result = subprocess.CompletedProcess(argv, 0, "")
            print(result)
            return result
        if argv[:2] == ["env", "LC_ALL=C"]:
            result = real_run(argv, **kwargs)
            print(result)
            return result
        assert argv[:3] == ["xset", "dpms", "force"], argv
        power.append((idle, argv[3]))
        result = subprocess.CompletedProcess(argv, 0)
        print(result)
        return result

    def run_ticks():
        """Advance through muted and unmuted standby and wake transitions.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle, muted
        for idle, muted in (
            (300000, None), (10799999, False), (10800000, False), (200, False),
            (299999, True), (300000, True), (210, True),
        ):
            state.write_text("missing" if muted is None else "yes" if muted else "no", encoding="utf-8")
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module.subprocess, "run", execute)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert power == [(10800000, "off"), (200, "on"), (300000, "off"), (210, "on")], power
    print(None)


def test_hidden_dashboard_is_redrawn_every_five_seconds(monkeypatch, tmp_path):
    """The hidden frame is refreshed less often, a shown one every second.

    Parameters: monkeypatch - simulated graphical session; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_hidden_refresh")
    window, timers, loads, handlers, seen = _ManualWindow(), [], [], [], []
    now = 100.0
    socket = SimpleNamespace(close=lambda: None)

    class Loader:
        """Run background work at once."""

        def submit(self, work, *arguments):
            """Run the work.

            Parameters: self - fake pool; work - function; arguments - its arguments.
            Returns: a finished result.
            """
            print(f"self={type(self).__name__} work={work} arguments={len(arguments)}")
            value = work(*arguments)
            result = SimpleNamespace(done=lambda: True, result=lambda: value)
            print(result)
            return result

    def load(*arguments):
        """Record when a frame was read.

        Parameters: arguments - unused sources and folders.
        Returns: an empty frame.
        """
        print(f"arguments={len(arguments)}")
        loads.append(now)
        result = ("1920x1080+0+0", {})
        print(result)
        return result

    def run_ticks():
        """Hide the window for eleven seconds, then show it for two.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal now
        for second in range(14):
            now = 100.0 + second
            if second == 11:
                seen.extend(loads)
                loads.clear()
                handlers[0](socket, None)
            for _delay, callback in [timers.pop(0) for _ in range(len(timers))]:
                callback()
            while timers and timers[0][0] == 16:
                timers.pop(0)[1]()
            timers[:] = [timer for timer in timers if timer[0] != 16]
        print(None)

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(
        Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas(), READABLE=1))
    monkeypatch.setattr(module, "TkCanvas", _ManualCanvas)
    monkeypatch.setattr(module, "enable_smooth_text", lambda canvas: None)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now, time=lambda: now))
    monkeypatch.setattr(module, "ThreadPoolExecutor", lambda **options: SimpleNamespace(
        submit=Loader().submit, shutdown=lambda **flags: None))
    monkeypatch.setattr(module, "_load_dashboard", load)
    monkeypatch.setattr(module, "draw_dashboard", lambda *arguments: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *a, **k: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 10)
    monkeypatch.setattr(module, "activity_socket", lambda *name: socket)
    monkeypatch.setattr(module, "captured_activity", lambda source, toggle=False: toggle or set())
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(window, "after", lambda delay, callback: timers.append((delay, callback)))
    monkeypatch.setattr(window, "createfilehandler", lambda *a: handlers.append(a[-1]), raising=False)
    monkeypatch.setattr(window, "deletefilehandler", lambda *a: None, raising=False)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert seen == [100.0, 105.0, 110.0]
    assert loads == [111.0, 112.0, 113.0]
    print(None)
