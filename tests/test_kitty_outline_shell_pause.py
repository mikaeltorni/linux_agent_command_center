"""Outline helper idles while GNOME Shell restarts, then resumes."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import kitty_outline_helper as helper
from kitty_outline_shell_pause import SETTLE_SECONDS, ShellRestartPause


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        ([(0, True), (1, True)], [False, False]),
        ([(0, False), (1, False)], [False, False]),
        ([(0, True), (1, False), (3, True), (3 + SETTLE_SECONDS - 0.1, True), (3 + SETTLE_SECONDS, True)],
         [False, True, True, True, False]),
        ([(0, True), (1, False), (2, True), (3, False), (4, True), (2 + SETTLE_SECONDS, True), (4 + SETTLE_SECONDS, True)],
         [False, True, True, True, True, True, False]),
    ],
    ids=["steady", "never-managed", "restart", "second-drop-restarts-settle"],
)
def test_pause_follows_window_manager(samples: list, expected: list) -> None:
    """Pause from the first missing sample until the settle period ends.

    Parameters: samples - (time, manager ready) pairs; expected - paused states.
    Returns: None.
    """
    print(f"samples={samples} expected={expected}")
    pause = ShellRestartPause()
    assert [pause.update(ready, now) for now, ready in samples] == expected
    print(None)


@pytest.mark.parametrize("last_line", [b"QUIT\n", b""], ids=["quit", "eof"])
def test_run_defers_x11_work_while_paused(monkeypatch: pytest.MonkeyPatch, last_line: bytes) -> None:
    """Keep polling and protocol work off X11 until the Shell is back.

    Parameters: monkeypatch - pytest patcher; last_line - how the parent stops the helper.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} last_line={last_line!r}")
    app = object.__new__(helper.OutlineHelperApp)
    app.frames, app.display, app.summary_editor = {}, MagicMock(), MagicMock()
    app.display.window_manager_ready.return_value = False
    app.shell_pause = ShellRestartPause()
    app.shell_pause.update(True, 0.0)
    app._poll_geometries, app._shutdown = MagicMock(), MagicMock()
    handled: list[str] = []

    def handle(line: str) -> bool:
        """Record one handled line.

        Parameters: line - protocol line.
        Returns: True for QUIT.
        """
        print(f"line={line}")
        handled.append(line)
        print(line == "QUIT")
        return line == "QUIT"

    app._handle_line = handle
    read_fd, write_fd = os.pipe()
    os.write(write_fd, b"REMOVE n1\n" + last_line)
    os.close(write_fd)
    with os.fdopen(read_fd) as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert app.run() == 0
    app._poll_geometries.assert_not_called()
    app.summary_editor.poll.assert_not_called()
    app._shutdown.assert_called_once_with()
    assert handled == []
    print(None)


def test_run_applies_deferred_lines_after_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apply lines received during the pause once it ends, in order.

    Parameters: monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    app = object.__new__(helper.OutlineHelperApp)
    app.frames, app.display, app.summary_editor = {}, MagicMock(), MagicMock()
    monkeypatch.setattr("kitty_outline_shell_pause.SETTLE_SECONDS", 0.0)
    app.shell_pause = ShellRestartPause()
    app.shell_pause.update(True, 0.0)
    states = iter([False, False])
    app.display.window_manager_ready.side_effect = lambda: next(states, True)
    app._poll_geometries, app._shutdown = MagicMock(), MagicMock()
    handled: list[str] = []
    read_fd, write_fd = os.pipe()

    def handle(line: str) -> bool:
        """Record one line and close the pipe after the last.

        Parameters: line - protocol line.
        Returns: False, so only end of input stops the helper.
        """
        print(f"line={line}")
        handled.append(line)
        if line == "REMOVE n2":
            os.close(write_fd)
        print(False)
        return False

    app._handle_line = handle
    os.write(write_fd, b"REMOVE n1\nREMOVE n2\n")
    with os.fdopen(read_fd) as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert app.run() == 0
    assert handled == ["REMOVE n1", "REMOVE n2"]
    assert app._poll_geometries.called
    print(None)


@pytest.mark.parametrize(
    ("ready_checks", "sampled", "placed"),
    [(1, 1, 0), (4, 3, 1), (6, 3, 3)],
    ids=["while-sampling", "while-placing", "no-restart"],
)
def test_pass_stops_when_shell_restarts(ready_checks: int, sampled: int, placed: int) -> None:
    """Stop a running pass at the next terminal once the window manager is gone.

    Parameters: ready_checks - successful checks before the restart;
        sampled - terminals read; placed - terminals placed.
    Returns: None.
    """
    print(f"ready_checks={ready_checks} sampled={sampled} placed={placed}")
    app = object.__new__(helper.OutlineHelperApp)
    app.frames, app.display = {name: MagicMock() for name in ("n1", "n2", "n3")}, MagicMock()
    app.shell_pause = ShellRestartPause()
    states = iter([True] * ready_checks)
    app.display.window_manager_ready.side_effect = lambda: next(states, False)
    app._sample_host = MagicMock(return_value=(0, (0, 0, 10, 10)))
    app._place_host = MagicMock(return_value=False)
    app._apply_indexes, app._apply_cli_ids = MagicMock(), MagicMock()
    assert app._place_all() is False
    assert (app._sample_host.call_count, app._place_host.call_count) == (sampled, placed)
    print(None)


def test_lines_after_restart_begins_are_kept() -> None:
    """Return unapplied lines when the Shell restarts between two updates.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    app = object.__new__(helper.OutlineHelperApp)
    app.display, app.summary_editor = MagicMock(), MagicMock()
    app.display.window_manager_ready.side_effect = [True, False]
    app.shell_pause = ShellRestartPause()
    app._handle_line = MagicMock(return_value=False)
    assert app._apply_lines("REMOVE n1\nREMOVE n2\npart") == (False, "REMOVE n2\npart")
    app._handle_line.assert_called_once_with("REMOVE n1")
    print(None)
