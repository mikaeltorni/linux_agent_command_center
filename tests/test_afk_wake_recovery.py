"""Keep window positions through long, repeated and interrupted monitor standby."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from test_afk_indicator_common import SCRIPT, _load_afk_module, _ManualCanvas, _ManualWindow

MAIN = ["DP-4", "SAM", "Odyssey G70B", "samsung"]
SIDE = ["HDMI-0", "SAM", "LU28R55", "side"]
MODE = "3840x2160@60.000"


def display_reply(serial, full):
    """Build Mutter's reply for the full desktop or the main display alone.
    Parameters: serial - configuration serial; full - whether the side display is connected.
    Returns: JSON text in busctl's format.
    """
    print(f"serial={serial} full={full}")
    current = {"is-current": {"type": "b", "data": True}}
    panels = [MAIN, SIDE] if full else [MAIN]
    monitors = [[panel, [[MODE, 3840, 2160, 60.0, 1.0, [1.0], current]], {}] for panel in panels]
    layout = [[3840 * i, 0, 1.0, 0, i == 0, [panel], {}] for i, panel in enumerate(panels)]
    result = json.dumps({"data": [serial, monitors, layout, {"layout-mode": {"type": "u", "data": 2}}]})
    print(result)
    return result


@pytest.mark.parametrize("scenario,runs,captures,restores", [
    # Each run lists (seconds, idle, side display connected).
    ("late_reconnect", [[(1, 100, True), (60, 0, False), (30, 0, True)]], ["full"], 1),
    ("standby_while_collapsed", [[(1, 100, True), (5, 0, False), (3, 100, False), (9, 0, True)]], ["full"], 1),
    ("standby_after_recovery", [[(1, 100, True), (3, 0, False), (30, 0, True), (2, 100, True)]], ["full", "full"], 1),
    ("watcher_restart", [[(3, 100, True)], [(5, 0, False), (9, 0, True)]], ["full", "full"], 1),
    ("unchanged_serial", [[(3, 100, True), (3, 100, False)],
                          [(3, 100, False), (5, 0, False), (9, 0, True)]], ["full"], 1),
    ("restart_while_collapsed", [[(3, 100, True), (3, 100, False)], [(5, 0, False), (9, 0, True)]], ["full"], 1),
    ("abandoned_display", [[(1, 100, True), (700, 0, False), (9, 0, True)]], ["full"], 0),
])
def test_wake_keeps_full_desktop_positions(monkeypatch, tmp_path, scenario, runs, captures, restores):
    """Return windows using only the positions captured on the complete desktop.
    Parameters: monkeypatch - simulated desktop; tmp_path - tracker state; scenario - case label; runs - watcher
        lifetimes; captures - desktop at each capture; restores - expected restorations.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} scenario={scenario} runs={runs} captures={captures} restores={restores}")
    world = {"now": 0.0, "idle": 0, "full": True, "serial": 20}
    captured, restored = [], []
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))

    def execute(argv, **kwargs):
        """Answer the window helper and accept power commands.
        Parameters: argv - external command; kwargs - subprocess options.
        Returns: a successful result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        output = ""
        if str(argv[-1]).endswith("afk_windows.py"):
            desktop = "full" if world["full"] else "collapsed"
            output = json.dumps({"42": desktop})
            if kwargs["input"]:
                restored.append((desktop, json.loads(kwargs["input"])["42"]))
            else:
                captured.append(desktop)
        result = subprocess.CompletedProcess(argv, 0, output, "")
        print(result)
        return result

    for number, phases in enumerate(runs):
        module = _load_afk_module(f"acc_afk_recovery_{scenario}_{number}")
        window, ticks = _ManualWindow(), []

        def advance():
            """Play this watcher's timeline one second at a time.
            Parameters: none.
            Returns: None.
            """
            print("parameters=none")
            for seconds, idle, full in phases:
                for _ in range(seconds):
                    world["now"] += 1
                    world["idle"] = idle * 1000
                    if full != world["full"]:
                        world.update(full=full, serial=world["serial"] + (scenario != "unchanged_serial"))
                    ticks.pop(0)()
            print(None)

        monkeypatch.setattr(module, "spotify_playback_title", lambda *a, **k: None)
        monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
        monkeypatch.setattr(module, "idle_milliseconds", lambda: world["idle"])
        monkeypatch.setattr(module, "activity_socket", lambda: None)
        monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
        monkeypatch.setattr(module.time, "monotonic", lambda: world["now"])
        monkeypatch.setattr(module.subprocess, "check_output",
                            lambda *a, **k: display_reply(world["serial"], world["full"]))
        monkeypatch.setattr(module.subprocess, "run", execute)
        monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
        monkeypatch.setattr(window, "mainloop", advance)
        module.main()

    assert captured == captures
    assert restored == [("full", "full")] * restores
    print(None)
