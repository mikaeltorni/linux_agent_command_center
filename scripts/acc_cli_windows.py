"""Stable identifiers for Agent Command Center CLI windows.

Each outlined CLI window keeps one instance id. Later commands use that id
when a display number is reused.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def identify_cli_windows(
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], ...]:
    """Give each CLI window one stable identifier.

    Parameters: windows - CLI window mappings that may carry note_id,
        tmux_name, key, or instance_id.

    Returns: one record per identifiable window, in the given order.
    """
    print(f"windows={windows}")
    records = []
    for window in windows or ():
        record = _identifier_for_window(window)
        if record is not None:
            records.append(record)
    result = tuple(records)
    print(result)
    return result


def _identifier_for_window(window: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Copy one window and attach its stable instance id.

    Parameters: window - one CLI window mapping, or None.

    Returns: the window plus instance_id, or None when it has no identity.
    """
    print(f"window={window}")
    if not isinstance(window, Mapping):
        print(None)
        return None
    instance_id = _instance_id(window)
    if not instance_id:
        print(None)
        return None
    record = dict(window)
    record["instance_id"] = instance_id
    print(record)
    return record


def _instance_id(window: Mapping[str, Any]) -> str:
    """Choose the stable id already stored on one window.

    Parameters: window - one CLI window mapping.

    Returns: the first non-blank instance, note, tmux, or key id.
    """
    print(f"window={window}")
    for field in ("instance_id", "note_id", "tmux_name", "key"):
        value = str(window.get(field) or "").strip()
        if value:
            print(value)
            return value
    print("")
    return ""


def assign_in_progress_ids(
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], ...]:
    """Number the in-progress CLI windows from 0 through the last one.

    Parameters: windows - CLI window mappings, including the current window
        when it is in progress.

    Returns: in-progress windows in display order, each with display_id.
    """
    print(f"windows={windows}")
    identified = identify_cli_windows(windows)
    active = [
        (index, row)
        for index, row in enumerate(identified)
        if _is_in_progress(row)
    ]
    active.sort(key=_display_sort_key)
    numbered = []
    for display_id, (_index, row) in enumerate(active):
        record = dict(row)
        record["display_id"] = display_id
        numbered.append(record)
    result = tuple(numbered)
    print(result)
    return result


def _is_in_progress(window: Mapping[str, Any]) -> bool:
    """Return whether one identified window still counts as in progress.

    Parameters: window - one identified CLI window mapping.

    Returns: False when the window is explicitly idle or phase DONE.
    """
    print(f"window={window}")
    if "in_progress" in window and window.get("in_progress") is not None:
        result = bool(window.get("in_progress"))
        print(result)
        return result
    phase = str(window.get("phase") or "").strip().upper()
    result = phase != "DONE"
    print(result)
    return result


def _display_sort_key(item: tuple[int, Mapping[str, Any]]) -> tuple[int, int, int, int]:
    """Order one in-progress window by workspace, then position, then input.

    Parameters: item - pair of original index and identified window.

    Returns: a sort key that keeps the current window in the numbered set.
    """
    print(f"item={item}")
    index, window = item
    desktop = window.get("desktop")
    try:
        desktop_key = int(desktop) if desktop is not None else 10**9
    except (TypeError, ValueError):
        desktop_key = 10**9
    try:
        y_key = int(window.get("y") or 0)
    except (TypeError, ValueError):
        y_key = 0
    try:
        x_key = int(window.get("x") or 0)
    except (TypeError, ValueError):
        x_key = 0
    key = (desktop_key, y_key, x_key, index)
    print(key)
    return key
