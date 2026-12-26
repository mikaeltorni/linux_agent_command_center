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


def run_watcher(monkeypatch, module, world, reply, execute, timeline):
    """Run one watcher lifetime against a simulated desktop and clock.
    Parameters: monkeypatch - patches; module - loaded watcher; world - clock and idle seconds; reply - display state
        query; execute - external command stand-in; timeline - callable that plays the queued ticks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} module={module} world={world} reply={reply} execute={execute} timeline={timeline}")
    window, ticks = _ManualWindow(), []
    monkeypatch.setattr(module, "spotify_playback_title", lambda *a, **k: None)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: world["idle"])
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module.time, "monotonic", lambda: world["now"])
    monkeypatch.setattr(module.subprocess, "check_output", reply)
    monkeypatch.setattr(module.subprocess, "run", execute)
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    monkeypatch.setattr(window, "mainloop", lambda: timeline(ticks))
    module.main()
    print(None)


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
        if str(argv[-1]).endswith("acc-afk-windows"):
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

        def advance(ticks):
            """Play this watcher's timeline one second at a time.
            Parameters: ticks - queued watcher callbacks.
            Returns: None.
            """
            print(f"ticks={ticks}")
            for seconds, idle, full in phases:
                for _ in range(seconds):
                    world["now"] += 1
                    world["idle"] = idle * 1000
                    if full != world["full"]:
                        world.update(full=full, serial=world["serial"] + (scenario != "unchanged_serial"))
                    ticks.pop(0)()
            print(None)

        run_watcher(monkeypatch, module, world, lambda *a, **k: display_reply(world["serial"], world["full"]),
                    execute, advance)

    assert captured == captures
    assert restored == [("full", "full")] * restores
    print(None)


TOP = ["DP-0", "GSM", "LG HDR 4K", "top"]
FULL_LAYOUT = [(0, 0, 0, False, [TOP]), (0, 2160, 0, True, [MAIN]), (3840, 1544, 3, False, [SIDE])]
MIRRORED = [(0, 0, 0, True, [TOP, MAIN])]


def three_monitor_reply(serial, layout, connected):
    """Build Mutter's reply for the user's three-monitor desktop.
    Parameters: serial - configuration serial; layout - logical monitors; connected - attached panels.
    Returns: JSON text in busctl's format.
    """
    print(f"serial={serial} layout={layout} connected={connected}")
    active = [panel for row in layout for panel in row[4]]
    monitors = [[panel, [[MODE, 3840, 2160, 60.0, 1.0, [1.0],
                          {"is-current": {"type": "b", "data": True}} if panel in active else {}]], {}]
                for panel in connected]
    logical = [[x, y, 1.0, transform, primary, panels, {}] for x, y, transform, primary, panels in layout]
    result = json.dumps({"data": [serial, monitors, logical, {"layout-mode": {"type": "u", "data": 2}}]})
    print(result)
    return result


class ThreeMonitorDesktop:
    """Simulated desktop whose side monitor can lose its link while waking."""

    def __init__(self, fallback, works_on, windows, serial_step):
        """Start idle on the complete desktop.
        Parameters: fallback - layout after a link drop; works_on - restore attempt that holds; windows - whether the
            window helper works; serial_step - serial change per layout.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} fallback={fallback} works_on={works_on} windows={windows} serial_step={serial_step}")
        self.fallback, self.works_on, self.windows, self.serial_step = fallback, works_on, windows, serial_step
        self.world = {"now": 0.0, "idle": 100_000}
        self.serial, self.layout, self.link_back = 20, FULL_LAYOUT, 0.0
        self.applied, self.restored = [], []
        print(None)

    def drop_link(self):
        """Disconnect the side monitor for one second, as its HDMI link did.
        Parameters: self - simulated desktop.
        Returns: None.
        """
        print(f"self={self}")
        self.layout, self.link_back = self.fallback, self.world["now"] + 1
        self.serial += self.serial_step
        print(None)

    def reply(self, *args, **kwargs):
        """Report the simulated desktop.
        Parameters: self - simulated desktop; args - display query; kwargs - subprocess options.
        Returns: JSON text in busctl's format.
        """
        print(f"self={self} args={args} kwargs={kwargs}")
        back = self.world["now"] >= self.link_back
        result = three_monitor_reply(self.serial, self.layout if back else MIRRORED,
                                     [TOP, MAIN, SIDE] if back else [TOP, MAIN])
        print(result)
        return result

    def execute(self, argv, **kwargs):
        """Answer the window helper and apply or lose the requested layout.
        Parameters: self - simulated desktop; argv - external command; kwargs - subprocess options.
        Returns: a successful result.
        """
        print(f"self={self} argv={argv} kwargs={kwargs}")
        output = ""
        if "ApplyMonitorsConfig" in argv:
            self.applied.append((self.world["now"], argv[argv.index("ApplyMonitorsConfig") + 3:]))
            if len(self.applied) >= self.works_on:
                self.layout = FULL_LAYOUT
                self.serial += self.serial_step
            else:
                self.drop_link()
        elif str(argv[-1]).endswith("acc-afk-windows") and self.windows:
            output = json.dumps({"42": "full"})
            if kwargs["input"]:
                self.restored.append(self.layout)
        result = subprocess.CompletedProcess(argv, 0, output, "")
        print(result)
        return result

    def timeline(self, ticks):
        """Stay idle briefly, then wake with a link drop and use the desktop for two minutes.
        Parameters: self - simulated desktop; ticks - queued watcher callbacks.
        Returns: None.
        """
        print(f"self={self} ticks={ticks}")
        for second in range(1, 124):
            self.world["now"] = float(second)
            if second == 3:
                self.world["idle"] = 0
                self.drop_link()
            ticks.pop(0)()
        print(None)


@pytest.mark.parametrize("scenario,fallback,works_on,windows,serial_step,attempts", [
    ("mirrored_and_side_off", MIRRORED, 1, True, 1, 1),
    ("side_off", FULL_LAYOUT[:2], 1, True, 1, 1),
    ("mirrored_with_all_active", [*MIRRORED, FULL_LAYOUT[2]], 1, True, 1, 1),
    ("link_drops_again", MIRRORED, 3, True, 1, 3),
    ("serial_kept", MIRRORED, 3, True, 0, 3),
    ("no_window_helper", MIRRORED, 3, False, 1, 3),
    ("never_stable", MIRRORED, 99, True, 1, 6),
])
def test_wake_restores_every_monitor(monkeypatch, tmp_path, scenario, fallback, works_on, windows, serial_step, attempts):
    """Undo the layout Mutter falls back to when a side monitor's link drops during wake.
    Parameters: monkeypatch - simulated desktop; tmp_path - tracker state; scenario - case label; fallback - layout after
        a link drop; works_on - restore attempt that holds; windows - whether the window helper works; serial_step -
        serial change per layout; attempts - expected restore requests.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} scenario={scenario} fallback={fallback} works_on={works_on} "
          f"windows={windows} serial_step={serial_step} attempts={attempts}")
    desktop = ThreeMonitorDesktop(fallback, works_on, windows, serial_step)
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    module = _load_afk_module(f"acc_afk_three_{scenario}")
    run_watcher(monkeypatch, module, desktop.world, desktop.reply, desktop.execute, desktop.timeline)

    applied = desktop.applied
    assert len(applied) == attempts, applied
    assert all(later - earlier >= 5 for (earlier, _), (later, _) in zip(applied, applied[1:])), applied
    expected = ["1", "3"]
    for x, y, transform, primary, panels in FULL_LAYOUT:
        expected += [str(x), str(y), "1.0", str(transform), str(primary).lower(), "1", panels[0][0], MODE, "0"]
    assert all(command == [*expected, "0"] for _, command in applied), applied
    recovered = works_on <= attempts
    assert (desktop.layout == FULL_LAYOUT) == recovered
    assert desktop.restored == [FULL_LAYOUT] * (recovered and windows)
    print(None)
