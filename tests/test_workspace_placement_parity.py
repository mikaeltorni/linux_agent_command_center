#!/usr/bin/env python3
"""Drift guard: ACC window placement must match Phrase Automation's contract.

Agent Command Center deliberately does not import Phrase Automation — both
repositories stay independently installable. That independence is exactly how
the two placement paths drifted apart before (ACC routed only a monitor while
Phrase Automation routed workspace, monitor, and tile), so a raw command-line
launch stayed on the workspace it was typed in.

These tests read the Phrase Automation sources when that checkout is present
and assert the shared constants, D-Bus names, and placement order still agree.
They skip on machines without the sibling repository so a clean install of
Agent Command Center alone still runs a green suite.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import subprocess
from pathlib import Path

import pytest

import acc_workspace_placement

PHRASE_AUTOMATION_ROOT = Path.home() / "projects" / "phrase_automation"
MONITOR_PLACEMENT_SOURCE = (
    PHRASE_AUTOMATION_ROOT / "src" / "notes" / "workspace_monitor_placement.py"
)
WORKSPACE_RUNTIME_SOURCE = (
    PHRASE_AUTOMATION_ROOT / "src" / "notes" / "workspace_runtime.py"
)


def _load_monitor_placement():
    """Import Phrase Automation's monitor placement module, or skip.

    Returns:
        The imported module. The module only depends on the standard library,
        so it loads standalone without the rest of the package.
    """
    if not MONITOR_PLACEMENT_SOURCE.is_file():
        pytest.skip("phrase_automation checkout is not present on this machine")
    spec = importlib.util.spec_from_file_location(
        "pa_workspace_monitor_placement", MONITOR_PLACEMENT_SOURCE
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module_constant(source: Path, name: str) -> object:
    """Return one literal module-level constant parsed from a source file.

    Args:
        source: Python file to parse. Missing files skip the calling test.
        name: Module-level assignment target to read.

    Returns:
        The literal value assigned to ``name``.
    """
    if not source.is_file():
        pytest.skip("phrase_automation checkout is not present on this machine")
    tree = ast.parse(source.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {source}")


def test_monitor_range_matches_phrase_automation():
    """Both systems accept the same 1-based monitor numbers."""
    module = _load_monitor_placement()

    assert acc_workspace_placement.MONITOR_MIN == 1
    assert acc_workspace_placement.MONITOR_MAX == module.MONITOR_COUNT


def test_tile_modes_and_methods_match_phrase_automation():
    """Tile names and their D-Bus methods are shared, not re-invented."""
    module = _load_monitor_placement()

    assert set(acc_workspace_placement.TILE_MODES) == set(module.TILE_MODES)
    assert (
        acc_workspace_placement._TILE_HALF_METHODS == module._TILE_HALF_METHODS
    )


def test_monitor_hotkeys_dbus_names_match_phrase_automation():
    """Both systems drive the same MonitorWindowHotkeys extension endpoint."""
    module = _load_monitor_placement()

    assert (
        acc_workspace_placement.MONITOR_WINDOW_HOTKEYS_BUS
        == module.MONITOR_WINDOW_HOTKEYS_BUS
    )
    assert (
        acc_workspace_placement.MONITOR_WINDOW_HOTKEYS_PATH
        == module.MONITOR_WINDOW_HOTKEYS_PATH
    )
    assert (
        acc_workspace_placement.MONITOR_WINDOW_HOTKEYS_INTERFACE
        == module.MONITOR_WINDOW_HOTKEYS_INTERFACE
    )


def test_workspace_range_matches_phrase_automation():
    """A project workspace number means the same thing in both systems."""
    workspace_count = _module_constant(WORKSPACE_RUNTIME_SOURCE, "WORKSPACE_COUNT")

    assert acc_workspace_placement.WORKSPACE_MIN == 1
    assert acc_workspace_placement.WORKSPACE_MAX == workspace_count


def test_workspace_move_uses_the_phrase_automation_xdotool_verb():
    """Both systems move a window's desktop with the same 0-based xdotool call."""
    if not WORKSPACE_RUNTIME_SOURCE.is_file():
        pytest.skip("phrase_automation checkout is not present on this machine")
    phrase_source = WORKSPACE_RUNTIME_SOURCE.read_text(encoding="utf-8")
    acc_source = inspect.getsource(acc_workspace_placement._move_window_to_workspace)

    assert "set_desktop_for_window" in phrase_source
    assert "set_desktop_for_window" in acc_source
    assert "workspace - 1" in acc_source


def test_placement_applies_workspace_then_monitor_then_tile():
    """ACC keeps Phrase Automation's run_terminal_placement ordering.

    Phrase Automation moves the workspace first and only then hands the focused
    window to the monitor and tile D-Bus methods, in that order. The observed
    call sequence is asserted rather than the source layout.
    """
    module = _load_monitor_placement()
    steps: list[str] = []

    def fake_run(command, **_kwargs):
        if command[1] == "search":
            return subprocess.CompletedProcess(command, 0, "808\n", "")
        if command[1] == "set_desktop_for_window":
            steps.append("workspace")
        elif command[1] == "get_desktop_for_window":
            # Confirm the move so the settle loop converges, exactly as a real
            # window manager reports the new desktop back to xdotool.
            return subprocess.CompletedProcess(command, 0, "2\n", "")
        elif command[0].endswith("gdbus"):
            steps.append(command[-1].rsplit(".", 1)[-1])
        return subprocess.CompletedProcess(command, 0, "", "")

    assert acc_workspace_placement.place_terminal_process(
        808,
        workspace=3,
        monitor=2,
        tile="top",
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=lambda _seconds: None,
    )

    # The workspace is settled before monitor/half tiling, and the new
    # terminal's application grid is applied last on its destination desktop.
    deduped = [step for index, step in enumerate(steps) if index == 0 or step != steps[index - 1]]
    assert deduped == [
        "workspace",
        module.move_to_monitor_method(2),
        module.tile_half_method("top"),
        "808",
    ]
