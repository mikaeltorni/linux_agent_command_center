"""Tests for the published window numbering and the number-focus hotkey CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import window_selector
from acc_window_index import (
    IndexedWindow,
    publish_window_index,
    read_window_index,
    window_index_path,
)


def _window(number: int, x11_id: int, desktop: int | None = 0) -> IndexedWindow:
    """Build one published terminal for the tests."""
    return IndexedWindow(
        note_id=f"n{number}",
        number=number,
        x11_id=x11_id,
        desktop=desktop,
        x=number * 100,
        y=0,
        width=640,
        height=480,
    )


def _ok(*_args, **_kwargs) -> subprocess.CompletedProcess[str]:
    """Return a successful CompletedProcess for injected runners."""
    return subprocess.CompletedProcess(args=[], returncode=0, stdout="0\n", stderr="")


def test_publish_and_read_round_trip(tmp_path: Path):
    """What the helper publishes is exactly what a hotkey press reads back."""
    path = tmp_path / "outline_window_index.json"
    windows = [_window(1, 0x11), _window(2, 0x22, desktop=3)]

    assert publish_window_index(windows, path) is True
    assert read_window_index(path) == windows


def test_publish_replaces_the_file_atomically(tmp_path: Path):
    """No temporary leftovers, and the newest numbering wins."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    publish_window_index([_window(1, 0x99)], path)

    assert [window.x11_id for window in read_window_index(path)] == [0x99]
    assert [entry.name for entry in tmp_path.iterdir()] == [path.name]


def test_read_window_index_tolerates_missing_and_broken_files(tmp_path: Path):
    """A stale or half-written file must not raise at the operator."""
    missing = tmp_path / "nope.json"
    assert read_window_index(missing) == []

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert read_window_index(broken) == []

    wrong_shape = tmp_path / "wrong.json"
    wrong_shape.write_text(json.dumps({"windows": "nope"}), encoding="utf-8")
    assert read_window_index(wrong_shape) == []

    partial = tmp_path / "partial.json"
    partial.write_text(
        json.dumps({"windows": [{"number": 1}, {"note_id": "n", "number": "x"}]}),
        encoding="utf-8",
    )
    assert read_window_index(partial) == []


def test_window_index_path_follows_the_tracker_state_root(tmp_path, monkeypatch):
    """The published file lives beside the other tracker state."""
    monkeypatch.delenv("ACC_STATE_DIR", raising=False)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "legacy"))
    assert window_index_path() == tmp_path / "legacy/outline_window_index.json"

    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path / "preferred"))
    assert window_index_path() == tmp_path / "preferred/outline_window_index.json"


def _focused(tmp_path, monkeypatch, windows, number, desktop):
    """Focus a badge number and tell which X11 window was activated.

    Parameters: tmp_path - state folder; monkeypatch - environment fixture; windows - published windows;
        number - badge; desktop - workspace xdotool reports, None when it fails.
    Returns: the activated X11 ID, or None.
    """
    print(f"windows={windows} number={number} desktop={desktop}")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    publish_window_index(windows, tmp_path / "outline_window_index.json")
    found = []

    def run(argv, **kwargs):
        """Answer as xdotool.

        Parameters: argv - command; kwargs - unused options.
        Returns: the finished command.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[1] == "windowactivate":
            found.append(int(argv[-1]))
        failed = argv[1] == "get_desktop" and desktop is None
        result = subprocess.CompletedProcess(argv, int(failed), stdout=f"{desktop}\n", stderr="")
        print(result)
        return result

    window_selector.main([str(number)], which=lambda _n: "/usr/bin/xdotool", run=run)
    result = found[0] if found else None
    print(result)
    return result


def test_number_is_scoped_to_the_current_workspace(tmp_path, monkeypatch):
    """Numbers restart per workspace, so the lookup includes the desktop.

    Parameters: tmp_path - state folder; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    windows = [_window(1, 0x11, desktop=0), _window(1, 0x22, desktop=1)]
    assert _focused(tmp_path, monkeypatch, windows, 1, 0) == 0x11
    assert _focused(tmp_path, monkeypatch, windows, 1, 1) == 0x22
    assert _focused(tmp_path, monkeypatch, windows, 2, 0) is None
    # Unknown current desktop still resolves rather than doing nothing.
    assert _focused(tmp_path, monkeypatch, windows, 1, None) == 0x11
    print(None)


def test_number_skips_windows_without_an_x11_id(tmp_path, monkeypatch):
    """A frame the helper could not resolve is not a focus target.

    Parameters: tmp_path - state folder; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    windows = [
        IndexedWindow("n1", 1, 0, 0, 0, 0, 640, 480),
        IndexedWindow("n2", 1, 0x33, 0, 0, 0, 640, 480),
    ]
    assert _focused(tmp_path, monkeypatch, windows, 1, 0) == 0x33
    print(None)


def test_cli_focuses_the_numbered_window(tmp_path, monkeypatch):
    """Ctrl+Super+2 activates exactly the terminal whose badge shows 2."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11), _window(2, 0x22)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        stdout = "0\n" if argv[1] == "get_desktop" else ""
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout=stdout, stderr="")

    assert window_selector.main(["2"], which=lambda _n: "/usr/bin/xdotool", run=run) == 0
    assert calls[-1] == ["/usr/bin/xdotool", "windowactivate", "--sync", str(0x22)]
    assert not any(call[1] == "mousemove" for call in calls)


def test_cli_focuses_note_id_across_workspaces_and_centers_pointer(tmp_path, monkeypatch):
    """The status menu enters the selected agent and centers the pointer."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11), _window(2, 0x22, desktop=3)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="", stderr="")

    assert window_selector.main(
        ["--note-id", "n2"], which=lambda _name: "/usr/bin/xdotool", run=run
    ) == 0
    assert calls == [
        ["/usr/bin/xdotool", "windowactivate", "--sync", str(0x22)],
        ["/usr/bin/xdotool", "mousemove", "--sync", "520", "240"],
    ]


def test_cli_does_not_guess_when_note_id_is_not_published(tmp_path, monkeypatch):
    """A stale menu row never focuses an unrelated terminal."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return _ok()

    assert window_selector.main(
        ["--note-id", "missing"], which=lambda _name: "/usr/bin/xdotool", run=run
    ) == 1
    assert calls == []


def test_cli_reports_a_number_that_is_not_on_screen(tmp_path, monkeypatch):
    """Pressing 7 with three terminals open focuses nothing and exits 1."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="0\n", stderr="")

    assert window_selector.main(["7"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1
    assert not any("windowactivate" in call for call in calls)


def test_cli_without_a_published_numbering_exits_without_touching_x11(tmp_path, monkeypatch):
    """No helper, no numbering: fail quietly instead of guessing a window."""
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return _ok()

    assert window_selector.main(["1"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1
    assert calls == []


def test_cli_rejects_numbers_outside_the_addressable_range(tmp_path, monkeypatch, capsys):
    """1..20 only — the Shift row stops at 20 as requested."""
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    for bad in ("0", "21", "abc", "-3"):
        try:
            window_selector.main([bad], which=lambda _n: "/usr/bin/xdotool", run=_ok)
        except SystemExit as exc:
            assert exc.code == 2, bad
        else:  # pragma: no cover - guard: argparse must reject these
            raise AssertionError(f"accepted out-of-range number {bad!r}")
    capsys.readouterr()


def test_cli_list_prints_every_published_number(tmp_path, monkeypatch, capsys):
    """`--list` is the documented machine-readable view on stdout."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(2, 0x22), _window(1, 0x11)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    assert window_selector.main(["--list"], which=lambda _n: None, run=_ok) == 0

    lines = capsys.readouterr().out.strip().splitlines()
    assert [line.split("\t")[0] for line in lines] == ["1", "2"]
    assert lines[0].split("\t")[1] == str(0x11)


def test_cli_reports_a_failed_activation(tmp_path, monkeypatch):
    """A rejected windowactivate is an error, not a silent success."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    def run(argv, **_kwargs):
        if argv[1] == "get_desktop":
            return subprocess.CompletedProcess(args=argv, returncode=0, stdout="0\n", stderr="")
        return subprocess.CompletedProcess(args=argv, returncode=1, stdout="", stderr="no")

    assert window_selector.main(["1"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1


def _install_next_unviewed_task(monkeypatch, tmp_path):
    """Publish one unread agent whose window center is easy to check.

    Parameters: monkeypatch - environment fixture; tmp_path - state folder.
    Returns: the X11 ID of its window.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    window = IndexedWindow("unread", 3, 0x33, 1, 100, 200, 640, 480)
    publish_window_index([window], tmp_path / "outline_window_index.json")
    agent = {"key": "agent", "session_id": "session", "tmux_name": "acc-test", "phase": "DONE",
             "ready_completed_at": "2026-01-01T00:00:00+00:00"}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{**agent, "note_id": "unread"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [agent]}]}))
    (tmp_path / "model-status-unread.json").write_text(json.dumps([["session", {
        "phase": "DONE", "unread": True, "confirmed": True, "completedAt": agent["ready_completed_at"]}]]))
    print(window.x11_id)
    return window.x11_id


def test_next_unviewed_moves_pointer_to_the_window_center(tmp_path, monkeypatch):
    """The Super+§ picker centers the pointer after activating its target."""
    task = _install_next_unviewed_task(monkeypatch, tmp_path)
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        if argv[1] == "get_desktop":
            stdout = "1\n"
        elif argv[1] == "getactivewindow":
            stdout = "0x99\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(
            args=argv, returncode=0, stdout=stdout, stderr=""
        )

    assert window_selector.main(
        ["--next-unviewed"], which=lambda _name: "/usr/bin/xdotool", run=run
    ) == 0
    assert calls[-2:] == [
        ["/usr/bin/xdotool", "windowactivate", "--sync", str(task)],
        ["/usr/bin/xdotool", "mousemove", "--sync", "420", "440"],
    ]
    viewed = json.loads((tmp_path / "window-cycle-viewed.json").read_text())
    assert viewed == {"session": "2026-01-01T00:00:00+00:00"}


def test_next_unviewed_does_not_acknowledge_when_pointer_move_fails(
    tmp_path, monkeypatch
):
    """A failed center move leaves the completion eligible for another try."""
    _install_next_unviewed_task(monkeypatch, tmp_path)
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        if argv[1] == "get_desktop":
            stdout = "1\n"
        elif argv[1] == "getactivewindow":
            stdout = "0x99\n"
        else:
            stdout = ""
        status = 1 if argv[1] == "mousemove" else 0
        return subprocess.CompletedProcess(
            args=argv, returncode=status, stdout=stdout, stderr="failed"
        )

    assert window_selector.main(
        ["--next-unviewed"], which=lambda _name: "/usr/bin/xdotool", run=run
    ) == 1
    assert calls[-1] == ["/usr/bin/xdotool", "mousemove", "--sync", "420", "440"]
    assert not (tmp_path / "window-cycle-viewed.json").exists()


def test_window_without_a_size_gets_no_pointer(tmp_path, monkeypatch):
    """A window without positive dimensions has no center to target.

    Parameters: tmp_path - state folder; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    publish_window_index([IndexedWindow("n1", 1, 0x11, 0, 100, 200, 0, 480)], tmp_path / "outline_window_index.json")
    calls = []

    def run(argv, **kwargs):
        """Record a command.

        Parameters: argv - command; kwargs - unused options.
        Returns: the finished command.
        """
        print(f"argv={argv} kwargs={kwargs}")
        calls.append(argv[1])
        return _ok()

    assert window_selector.main(["--note-id", "n1"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1
    assert calls == ["windowactivate"]
    print(None)


def test_cli_without_xdotool_never_pretends_to_focus(tmp_path, monkeypatch):
    """A machine without xdotool reports failure instead of crashing."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    assert window_selector.main(["1"], which=lambda _n: None, run=_ok) == 1


def _grid_window(number: int, x11_id: int, x: int, y: int, desktop: int = 0) -> IndexedWindow:
    """Build one published terminal at a real tile position."""
    return IndexedWindow(
        note_id=f"n{number}",
        number=number,
        x11_id=x11_id,
        desktop=desktop,
        x=x,
        y=y,
        width=640,
        height=500,
    )


def _published_grid() -> list[IndexedWindow]:
    """Publish the ``1 2 3`` / ``4 5 6`` workspace used by the move tests."""
    return [
        _grid_window(1, 0x11, 0, 0),
        _grid_window(2, 0x22, 640, 0),
        _grid_window(3, 0x33, 1280, 0),
        _grid_window(4, 0x44, 0, 500),
        _grid_window(5, 0x55, 640, 500),
        _grid_window(6, 0x66, 1280, 500),
    ]


def _move_runner(active: int, calls: list[list[str]]):
    """Return an injectable runner that reports ``active`` as the focused window."""

    def run(argv, **_kwargs):
        calls.append(list(argv))
        if argv[1] == "get_desktop":
            stdout = "0\n"
        elif argv[1] == "getactivewindow":
            stdout = f"{active}\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout=stdout, stderr="")

    return run


def test_move_walks_the_grid_from_the_focused_terminal(tmp_path, monkeypatch):
    """Standing on 5: left focuses 4, right focuses 6, up focuses 2."""
    publish_window_index(_published_grid(), tmp_path / "outline_window_index.json")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    for direction, expected in (("left", 0x44), ("right", 0x66), ("up", 0x22)):
        calls: list[list[str]] = []
        assert (
            window_selector.main(
                ["--move", direction],
                which=lambda _n: "/usr/bin/xdotool",
                run=_move_runner(0x55, calls),
            )
            == 0
        ), direction
        assert calls[-1] == [
            "/usr/bin/xdotool",
            "windowactivate",
            "--sync",
            str(expected),
        ], direction


def test_move_follows_the_published_monitor_grid(tmp_path, monkeypatch):
    """The arrows walk per head, then cross to the head physically beside it.

    The bottom-left terminal and the portrait one are numbered on different
    heads, so "right" has to reach across the layout instead of ending the row.
    """
    windows = [
        IndexedWindow("n1", 1, 0x11, 0, 100, 100, 1280, 704, monitor=0),
        IndexedWindow("n2", 2, 0x22, 0, 3840, 2393, 2160, 1264, monitor=1),
        IndexedWindow("n3", 3, 0x33, 0, 0, 2400, 1920, 1264, monitor=2),
    ]
    publish_window_index(windows, tmp_path / "outline_window_index.json")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    for focused, direction, expected in (
        (0x33, "right", 0x22),
        (0x22, "left", 0x33),
        (0x11, "down", 0x33),
    ):
        calls: list[list[str]] = []
        assert (
            window_selector.main(
                ["--move", direction],
                which=lambda _n: "/usr/bin/xdotool",
                run=_move_runner(focused, calls),
            )
            == 0
        ), (focused, direction)
        assert calls[-1][-1] == str(expected), (focused, direction)


def test_an_index_without_monitors_is_still_readable(tmp_path):
    """A file written before the layout existed must not be dropped."""
    path = tmp_path / "outline_window_index.json"
    path.write_text(
        json.dumps(
            {
                "windows": [
                    {
                        "note_id": "n1",
                        "number": 1,
                        "x11_id": 0x11,
                        "desktop": 0,
                        "x": 0,
                        "y": 0,
                        "width": 640,
                        "height": 500,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    windows = read_window_index(path)

    assert [(win.number, win.x11_id, win.monitor) for win in windows] == [(1, 0x11, None)]


def test_move_through_perfectly_stacked_terminals_follows_the_badges(
    tmp_path, monkeypatch
):
    """Two terminals on the same box are walked in published-number order.

    The badges are keyed by note id and this CLI by X11 id, so without the
    published number as the tie-break the arrow could land on the terminal
    whose badge reads 2 while stepping "left" toward 1.
    """
    stacked = [
        IndexedWindow("n1", 1, 0xAA, 0, 0, 0, 640, 480),
        IndexedWindow("n2", 2, 0x11, 0, 0, 0, 640, 480),
        IndexedWindow("n3", 3, 0x33, 0, 640, 0, 640, 480),
    ]
    publish_window_index(stacked, tmp_path / "outline_window_index.json")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))

    for focused, direction, expected in (
        (0x33, "left", 0x11),
        (0x11, "left", 0xAA),
        (0xAA, "right", 0x11),
    ):
        calls: list[list[str]] = []
        assert (
            window_selector.main(
                ["--move", direction],
                which=lambda _n: "/usr/bin/xdotool",
                run=_move_runner(focused, calls),
            )
            == 0
        ), (focused, direction)
        assert calls[-1][-1] == str(expected), (focused, direction)


def test_move_at_the_grid_edge_focuses_nothing(tmp_path, monkeypatch):
    """Pressing down on the bottom row leaves the selection where it is."""
    publish_window_index(_published_grid(), tmp_path / "outline_window_index.json")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    assert (
        window_selector.main(
            ["--move", "down"],
            which=lambda _n: "/usr/bin/xdotool",
            run=_move_runner(0x55, calls),
        )
        == 1
    )
    assert not any("windowactivate" in call for call in calls)


def test_move_from_an_unrelated_window_enters_at_number_one(tmp_path, monkeypatch):
    """With focus outside the agent terminals, an arrow selects window 1."""
    publish_window_index(_published_grid(), tmp_path / "outline_window_index.json")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    assert (
        window_selector.main(
            ["--move", "right"],
            which=lambda _n: "/usr/bin/xdotool",
            run=_move_runner(0xDEAD, calls),
        )
        == 0
    )
    assert calls[-1] == ["/usr/bin/xdotool", "windowactivate", "--sync", str(0x11)]


def test_move_stays_on_the_workspace_of_the_focused_terminal(tmp_path, monkeypatch):
    """A neighbour is never a window sitting on another desktop."""
    publish_window_index(
        [
            _grid_window(1, 0x11, 0, 0, desktop=0),
            _grid_window(1, 0xAA, 640, 0, desktop=1),
        ],
        tmp_path / "outline_window_index.json",
    )
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    assert (
        window_selector.main(
            ["--move", "right"],
            which=lambda _n: "/usr/bin/xdotool",
            run=_move_runner(0x11, calls),
        )
        == 1
    )
    assert not any("windowactivate" in call for call in calls)


def test_move_rejects_an_unknown_direction(tmp_path, monkeypatch, capsys):
    """Only the four arrows are accepted, so a typo cannot focus a window."""
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    try:
        window_selector.main(
            ["--move", "sideways"], which=lambda _n: "/usr/bin/xdotool", run=_ok
        )
    except SystemExit as exc:
        assert exc.code == 2
    else:  # pragma: no cover - guard: argparse must reject this
        raise AssertionError("accepted an unknown direction")
    capsys.readouterr()


def test_move_and_a_number_cannot_be_combined(tmp_path, monkeypatch, capsys):
    """The hotkeys either jump to a badge or step the selection, never both."""
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    try:
        window_selector.main(
            ["3", "--move", "left"], which=lambda _n: "/usr/bin/xdotool", run=_ok
        )
    except SystemExit as exc:
        assert exc.code == 2
    else:  # pragma: no cover - guard: argparse must reject this
        raise AssertionError("accepted a number together with --move")
    capsys.readouterr()
