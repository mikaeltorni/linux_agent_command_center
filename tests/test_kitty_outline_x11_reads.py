"""Outline polling reads windows over its open X11 connection, never through commands."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import kitty_outline_helper as helper


def _app(display: MagicMock) -> helper.OutlineHelperApp:
    """Build an outline helper without opening a real display.

    Parameters: display - simulated X11 display.
    Returns: helper holding one tracked terminal.
    """
    print(f"display={object.__repr__(display)}")
    app = object.__new__(helper.OutlineHelperApp)
    app.display = display
    app.frames = {"n1": SimpleNamespace(spec=SimpleNamespace(x11_id=77))}
    app._place_all = MagicMock(return_value=False)
    print(object.__repr__(app))
    return app


def _forbid_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test when any subprocess is started.

    Parameters: monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setattr(subprocess, "run", MagicMock(side_effect=AssertionError("spawned a command")))
    print(None)


@pytest.mark.parametrize(
    ("client", "extents", "desktop", "expected"),
    [
        ((6, 2203, 1272, 2063), (0, 0, 37, 0), 5, (5, (6, 2166, 1272, 2100))),
        ((10, 20, 300, 200), (), 0xFFFFFFFF, (0xFFFFFFFF, (10, 20, 300, 200))),
        ((10, 20, 300, 200), (1, 2), None, (None, (10, 20, 300, 200))),
        (None, (0, 0, 37, 0), 5, (None, None)),
    ],
    ids=["titlebar", "sticky-without-extents", "unknown-desktop", "closed-window"],
)
def test_sample_uses_open_connection(monkeypatch, client, extents, desktop, expected) -> None:
    """Sample a terminal's workspace and visible box without starting a process.

    Parameters: monkeypatch - pytest patcher; client - root-relative client box;
        extents - published frame extents; desktop - published workspace;
        expected - sampled workspace and visible box.
    Returns: None.
    """
    print(f"client={client} extents={extents} desktop={desktop} expected={expected}")
    _forbid_commands(monkeypatch)
    display = MagicMock()
    display.client_box.return_value = client
    display.cardinals.side_effect = lambda win, name: {
        "_NET_FRAME_EXTENTS": extents,
        "_NET_WM_DESKTOP": () if desktop is None else (desktop,),
    }[name]
    app = _app(display)
    assert app._sample_host(app.frames["n1"]) == expected
    print(None)


@pytest.mark.parametrize(("published", "expected"), [((5,), 5), ((), None)])
def test_poll_reads_current_desktop_from_connection(monkeypatch, published, expected) -> None:
    """Read the viewed workspace from the root window on every poll.

    Parameters: monkeypatch - pytest patcher; published - root property values;
        expected - cached workspace.
    Returns: None.
    """
    print(f"published={published} expected={expected}")
    _forbid_commands(monkeypatch)
    display = MagicMock(root=1)
    display.cardinals.return_value = published
    app = _app(display)
    app._poll_geometries()
    display.cardinals.assert_called_once_with(1, "_NET_CURRENT_DESKTOP")
    assert app._current_desktop_cache == expected
    print(None)
