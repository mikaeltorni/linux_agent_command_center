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
    assert handled == (["REMOVE n1", "QUIT"] if last_line else [])
    print(None)


def test_run_applies_deferred_lines_after_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apply lines received during the pause once it ends, in order.

    Parameters: monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    app = object.__new__(helper.OutlineHelperApp)
    app.frames, app.display, app.summary_editor = {}, MagicMock(), MagicMock()
    app.shell_pause = MagicMock()
    states = iter([True, True, False])
    app.shell_pause.update.side_effect = lambda *_args: next(states, False)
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
