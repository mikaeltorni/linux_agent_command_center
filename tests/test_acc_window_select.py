"""Tests for the published window numbering and the number-focus hotkey CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import acc_window_select
from acc_window_index import (
    IndexedWindow,
    publish_window_index,
    read_window_index,
    select_window_number,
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
    monkeypatch.delenv("AGENT_COMMAND_CENTER_STATE_DIR", raising=False)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "legacy"))
    assert window_index_path() == tmp_path / "legacy/outline_window_index.json"

    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path / "preferred"))
    assert window_index_path() == tmp_path / "preferred/outline_window_index.json"


def test_select_window_number_is_scoped_to_the_current_workspace():
    """Numbers restart per workspace, so the lookup includes the desktop."""
    windows = [_window(1, 0x11, desktop=0), _window(1, 0x22, desktop=1)]

    assert select_window_number(windows, 1, 0).x11_id == 0x11
    assert select_window_number(windows, 1, 1).x11_id == 0x22
    assert select_window_number(windows, 2, 0) is None
    # Unknown current desktop still resolves rather than doing nothing.
    assert select_window_number(windows, 1, None).x11_id == 0x11


def test_select_window_number_skips_windows_without_an_x11_id():
    """A frame the helper could not resolve is not a focus target."""
    windows = [
        IndexedWindow("n1", 1, 0, 0, 0, 0, 640, 480),
        IndexedWindow("n2", 1, 0x33, 0, 0, 0, 640, 480),
    ]

    assert select_window_number(windows, 1, 0).x11_id == 0x33


def test_cli_focuses_the_numbered_window(tmp_path, monkeypatch):
    """Ctrl+Super+2 activates exactly the terminal whose badge shows 2."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11), _window(2, 0x22)], path)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        stdout = "0\n" if argv[1] == "get_desktop" else ""
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout=stdout, stderr="")

    assert acc_window_select.main(["2"], which=lambda _n: "/usr/bin/xdotool", run=run) == 0
    assert calls[-1] == ["/usr/bin/xdotool", "windowactivate", "--sync", str(0x22)]


def test_cli_reports_a_number_that_is_not_on_screen(tmp_path, monkeypatch):
    """Pressing 7 with three terminals open focuses nothing and exits 1."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(args=argv, returncode=0, stdout="0\n", stderr="")

    assert acc_window_select.main(["7"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1
    assert not any("windowactivate" in call for call in calls)


def test_cli_without_a_published_numbering_exits_without_touching_x11(tmp_path, monkeypatch):
    """No helper, no numbering: fail quietly instead of guessing a window."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return _ok()

    assert acc_window_select.main(["1"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1
    assert calls == []


def test_cli_rejects_numbers_outside_the_addressable_range(tmp_path, monkeypatch, capsys):
    """1..20 only — the Shift row stops at 20 as requested."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    for bad in ("0", "21", "abc", "-3"):
        try:
            acc_window_select.main([bad], which=lambda _n: "/usr/bin/xdotool", run=_ok)
        except SystemExit as exc:
            assert exc.code == 2, bad
        else:  # pragma: no cover - guard: argparse must reject these
            raise AssertionError(f"accepted out-of-range number {bad!r}")
    capsys.readouterr()


def test_cli_list_prints_every_published_number(tmp_path, monkeypatch, capsys):
    """`--list` is the documented machine-readable view on stdout."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(2, 0x22), _window(1, 0x11)], path)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))

    assert acc_window_select.main(["--list"], which=lambda _n: None, run=_ok) == 0

    lines = capsys.readouterr().out.strip().splitlines()
    assert [line.split("\t")[0] for line in lines] == ["1", "2"]
    assert lines[0].split("\t")[1] == str(0x11)


def test_cli_reports_a_failed_activation(tmp_path, monkeypatch):
    """A rejected windowactivate is an error, not a silent success."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))

    def run(argv, **_kwargs):
        if argv[1] == "get_desktop":
            return subprocess.CompletedProcess(args=argv, returncode=0, stdout="0\n", stderr="")
        return subprocess.CompletedProcess(args=argv, returncode=1, stdout="", stderr="no")

    assert acc_window_select.main(["1"], which=lambda _n: "/usr/bin/xdotool", run=run) == 1


def test_cli_without_xdotool_never_pretends_to_focus(tmp_path, monkeypatch):
    """A machine without xdotool reports failure instead of crashing."""
    path = tmp_path / "outline_window_index.json"
    publish_window_index([_window(1, 0x11)], path)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))

    assert acc_window_select.main(["1"], which=lambda _n: None, run=_ok) == 1
