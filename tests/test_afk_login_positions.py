"""Return windows to their exact saved positions after a reboot."""
import copy
import io
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test_afk_indicator_common import _load_afk_module

LEFT, RIGHT = [0, 0, 1920, 1080], [1920, 0, 1920, 1080]
HOME = [100, 100, 800, 600]
AWAY = [2000, 50, 700, 500]


def window(key, frame, title="t", maximized=False, workspace=0):
    """Describe one desktop window as the helper reports it.

    Parameters: key - stable identity; frame - rectangle; title - title hash;
        maximized - window state; workspace - zero-based workspace.
    Returns: a window record.
    """
    print(f"key={key} frame={frame} title={title} maximized={maximized} workspace={workspace}")
    result = {"key": key, "title": title, "workspace": workspace,
              "monitor": LEFT if frame[0] < 1920 else RIGHT, "placement": [frame, maximized, False]}
    print(result)
    return result


@pytest.fixture
def login(monkeypatch, tmp_path):
    """Simulate boots, time and a desktop that obeys placement requests.

    Parameters: monkeypatch - fixture; tmp_path - private state directory.
    Returns: desktop state with boot and run functions.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    module = _load_afk_module("acc_afk_login_positions")
    desk = SimpleNamespace(now=0.0, boot="a", monitors=[LEFT, RIGHT], windows={}, moves=[],
                           path=tmp_path / "afk-window-positions.json", memory=None)

    def helper(mode, payload=""):
        """Describe the desktop or apply requested placements.

        Parameters: mode - describe or place; payload - placement JSON.
        Returns: helper output text.
        """
        print(f"mode={mode} payload={payload}")
        if mode == "place":
            for xid, record in json.loads(payload).items():
                desk.moves.append(xid)
                desk.windows[xid].update({k: record[k] for k in ("workspace", "monitor", "placement")})
        result = json.dumps({"monitors": desk.monitors, "windows": desk.windows})
        print(result)
        return result

    def boot(name, windows):
        """Start a watcher in a boot with newly created windows.

        Parameters: name - boot identity; windows - desktop windows by XID.
        Returns: None.
        """
        print(f"name={name} windows={windows}")
        desk.boot, desk.windows, desk.moves = name, copy.deepcopy(windows), []
        desk.memory = module.WindowPositions(desk.path)
        print(None)

    def run(seconds):
        """Advance the watcher one second at a time.

        Parameters: seconds - simulated duration.
        Returns: None.
        """
        print(f"seconds={seconds}")
        for _ in range(seconds):
            desk.now += 1
            desk.memory.tick()
        print(None)

    monkeypatch.setattr(module.time, "monotonic", lambda: desk.now)
    monkeypatch.setitem(vars(module), "boot_identity", lambda: desk.boot)
    monkeypatch.setitem(vars(module), "run_window_helper", helper)
    desk.start, desk.run = boot, run
    print(desk)
    return desk


def test_reboot_returns_exact_frames_once(login):
    """Return frame, state and workspace, then leave user moves alone.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY, workspace=2), "2": window("big", RIGHT, maximized=True)})
    login.run(70)
    assert login.moves == []
    login.start("b", {"8": window("app", HOME), "9": window("big", HOME), "10": window("new", HOME)})
    login.run(30)
    assert login.windows["8"]["placement"] == [AWAY, False, False]
    assert login.windows["8"]["workspace"] == 2
    assert login.windows["9"]["placement"] == [RIGHT, True, False]
    assert login.windows["10"]["placement"] == [HOME, False, False]
    login.windows["8"]["placement"] = [HOME, False, False]
    login.run(700)
    assert login.windows["8"]["placement"] == [HOME, False, False]
    assert sorted(login.moves) == ["8", "9"]
    print(None)


def test_late_and_moving_windows_wait(login):
    """Restore an app that opens late, after its own startup moves stop.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    login.start("b", {})
    login.run(200)
    login.windows["5"] = window("app", HOME)
    for step in range(12):
        login.windows["5"]["placement"] = [[step, 0, 800, 600], False, False]
        login.run(1)
    login.run(20)
    assert login.windows["5"]["placement"] == [AWAY, False, False]
    print(None)


def test_same_app_windows_match_titles_then_order(login):
    """Tell windows of one app apart by title, then by their order.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    third = [300, 300, 500, 500]
    login.start("a", {"1": window("app", AWAY, "one"), "2": window("app", third, "two")})
    login.run(70)
    login.start("b", {"8": window("app", HOME, "two"), "9": window("app", HOME, "changed")})
    login.run(60)
    assert login.windows["8"]["placement"][0] == third
    assert login.windows["9"]["placement"][0] == AWAY
    print(None)


@pytest.mark.parametrize("interruption", ["watcher", "reboot"])
def test_pending_positions_survive_interruption(login, interruption):
    """Keep positions of windows that have not reopened yet.

    Parameters: login - simulated desktop; interruption - what restarts early.
    Returns: None.
    """
    print(f"login={login} interruption={interruption}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    login.start("b", {"7": window("other", HOME)})
    login.run(100)
    login.start("b" if interruption == "watcher" else "c", {"7": window("other", HOME), "8": window("app", HOME)})
    login.run(30)
    assert login.windows["8"]["placement"][0] == AWAY
    print(None)


def test_missing_monitor_does_not_replace_positions(login):
    """Keep saved positions while a monitor is briefly missing, before and after a reboot.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    login.monitors = [LEFT]
    login.windows["1"].update(window("app", HOME))
    login.run(300)
    login.start("b", {"8": window("app", HOME)})
    login.run(60)
    assert login.moves == []
    login.monitors = [LEFT, RIGHT]
    login.run(30)
    assert login.windows["8"]["placement"][0] == AWAY
    print(None)


@pytest.mark.parametrize("text", ["", "[]", '{"boot": "a"}', '{"boot": "a", "until": "x", "pending": 3, "windows": 4, "monitors": 5}'])
def test_invalid_state_starts_fresh(login, text):
    """Replace unreadable state with a new capture.

    Parameters: login - simulated desktop; text - damaged file content.
    Returns: None.
    """
    print(f"login={login} text={text}")
    login.path.write_text(text)
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    assert json.loads(login.path.read_text())["windows"]["1"]["placement"][0] == AWAY
    assert login.path.stat().st_mode & 0o777 == 0o600
    print(None)


def test_helper_describes_and_places(monkeypatch, capsys):
    """Identify windows without storing titles, and place only requested ones.

    Parameters: monkeypatch - fixture; capsys - captured helper output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    helper = Path(__file__).resolve().parents[1] / "scripts/afk_windows.py"
    desktop = Mock()
    desktop.Wnck.WindowMoveResizeMask = SimpleNamespace(X=1, Y=2, WIDTH=4, HEIGHT=8)
    display = desktop.Gdk.Display.get_default.return_value
    display.get_n_monitors.return_value = 2
    display.get_monitor.side_effect = lambda i: SimpleNamespace(
        get_geometry=lambda: SimpleNamespace(x=i * 1920, y=0, width=1920, height=1080))
    screen = desktop.Wnck.Screen.get_default.return_value
    windows = []
    for xid in (1, 2, 3):
        win = Mock()
        win.get_xid.return_value = xid
        win.get_pid.return_value = 50 + xid
        win.get_name.return_value = "secret title"
        win.get_class_group_name.return_value = "app"
        win.get_class_instance_name.return_value = "app"
        win.get_role.return_value = None
        win.is_skip_tasklist.return_value = False
        win.get_transient.return_value = "parent" if xid == 3 else None
        win.get_window_type.return_value = desktop.Wnck.WindowType.NORMAL
        win.is_maximized.return_value = win.is_fullscreen.return_value = False
        win.get_geometry.return_value = tuple(HOME)
        win.get_workspace.return_value.get_number.return_value = 0
        windows.append(win)
    screen.get_windows.return_value = windows
    monkeypatch.setitem(sys.modules, "gi", SimpleNamespace(require_version=lambda *a: None, repository=desktop))
    monkeypatch.setitem(sys.modules, "gi.repository", desktop)
    monkeypatch.setattr("subprocess.run", lambda *a, **k: SimpleNamespace(stdout="acc-one\t77\n"))
    real_read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: b"WINDOWID=2\0" if str(p) == "/proc/77/environ" else real_read(p))
    monkeypatch.setattr(sys, "argv", [str(helper), "describe"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    capsys.readouterr()
    runpy.run_path(str(helper), run_name="__main__")
    captured = capsys.readouterr()
    records = json.loads(captured.out)["windows"]
    assert set(records) == {"1", "2"}
    assert records["2"]["key"] == "tmux:acc-one"
    assert records["1"]["placement"] == [HOME, False, False]
    assert "secret title" not in captured.out + captured.err

    record = {**records["1"], "workspace": 4, "monitor": RIGHT, "placement": [AWAY, False, False]}
    gone = {**record, "monitor": [9, 9, 9, 9]}
    monkeypatch.setattr(sys, "argv", [str(helper), "place"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"1": record, "2": gone})))
    runpy.run_path(str(helper), run_name="__main__")
    assert windows[0].set_geometry.call_args.args[-4:] == tuple(AWAY)
    windows[0].move_to_workspace.assert_called_once_with(screen.get_workspace.return_value)
    windows[1].set_geometry.assert_not_called()
    print(None)


def test_monitor_dropout_returns_moved_windows(login):
    """Undo moves caused by a monitor that slept outside ACC standby.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    login.monitors = [LEFT]
    login.windows["1"].update(window("app", HOME))
    login.run(120)
    login.monitors = [LEFT, RIGHT]
    login.run(100)
    assert login.windows["1"]["placement"][0] == AWAY
    assert login.moves == ["1"]
    print(None)


def test_lasting_layout_change_is_accepted(login):
    """Learn positions on a new layout after half an hour of active use.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(70)
    login.monitors = [LEFT]
    login.windows["1"].update(window("app", HOME))
    login.run(1900)
    assert json.loads(login.path.read_text())["windows"]["1"]["placement"][0] == HOME
    assert login.moves == []
    print(None)


def test_shutdown_capture_keeps_closing_windows(login):
    """Remember windows that closed just before the reboot.

    Parameters: login - simulated desktop.
    Returns: None.
    """
    print(f"login={login}")
    login.start("a", {"1": window("app", AWAY)})
    login.run(59)
    login.windows = {}
    login.run(5)
    login.start("b", {"8": window("app", HOME)})
    login.run(30)
    assert login.windows["8"]["placement"][0] == AWAY
    print(None)
