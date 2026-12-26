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
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent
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


def test_native_placement_matches_phrase_automation():
    """Both systems share numbers, tile names and extension endpoints.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_monitor_placement()
    native = "".join((ROOT / f"src/placement/{name}.rs").read_text(encoding="utf-8") for name in ("mod", "desktop"))
    assert f"(1..={module.MONITOR_COUNT})" in native
    assert f"(1..={_module_constant(WORKSPACE_RUNTIME_SOURCE, 'WORKSPACE_COUNT')})" in native
    for name, method in module._TILE_HALF_METHODS.items():
        assert f'("{name}", "{method}")' in native
    assert f'"{module.MONITOR_WINDOW_HOTKEYS_BUS}"' in native
    assert f'"{module.MONITOR_WINDOW_HOTKEYS_PATH}"' in native
    assert "set_desktop_for_window" in WORKSPACE_RUNTIME_SOURCE.read_text(encoding="utf-8")
    print(None)
