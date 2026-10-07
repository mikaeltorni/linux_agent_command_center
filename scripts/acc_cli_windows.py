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
