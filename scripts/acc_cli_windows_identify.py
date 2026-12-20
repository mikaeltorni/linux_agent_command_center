"""scripts/acc_cli_windows.py — identify slice.
"""
from __future__ import annotations


import json
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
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
    state_dir: Path | None = None,
) -> tuple[dict[str, Any], ...]:
    """Return in-progress windows with their permanent numeric IDs.

    Parameters: windows - CLI window mappings; state_dir - optional state root.
    Returns: active windows with durable display IDs.
    """
    print(f"windows={windows} state_dir={state_dir}")
    numbered = assign_present_cli_window_ids(windows, state_dir)
    result = tuple(row for row in numbered if row["in_progress"])
    print(result)
    return result


def assign_present_cli_window_ids(
    windows: Iterable[Mapping[str, Any]] | None,
    state_dir: Path | None = None,
) -> tuple[dict[str, Any], ...]:
    """Assign permanent numeric IDs to every identifiable outlined window.

    Parameters: windows - outlined CLI windows; state_dir - optional state root.
    Returns: windows in display order with durable display_id and in_progress.
    """
    print(f"windows={windows} state_dir={state_dir}")
    identified = identify_cli_windows(windows)
    ordered = sorted(enumerate(identified), key=_display_sort_key)
    rows = [dict(row, in_progress=_is_in_progress(row)) for _, row in ordered]
    result = _allocate_cli_window_ids(rows, state_dir) if rows else ()
    print(result)
    return result


def _seed_cli_window_ids(connection: sqlite3.Connection, state_dir: Path | None) -> None:
    """Import the last visible numbers when upgrading from positional IDs.

    Parameters: connection - locked ledger transaction; state_dir - state root.
    Returns: None.
    """
    print(f"connection={connection} state_dir={state_dir}")
    try:
        payload = json.loads(cli_window_ids_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    windows = payload.get("windows", ()) if isinstance(payload, dict) else ()
    for row in windows if isinstance(windows, list) else ():
        if not isinstance(row, dict):
            continue
        identity = _instance_id(row)
        number = row.get("display_id")
        if identity and type(number) is int and number >= 0:
            connection.execute(
                "INSERT OR IGNORE INTO ids(instance_id, display_id) VALUES (?, ?)",
                (identity, number),
            )
    print(None)


def _allocate_cli_window_ids(
    rows: list[dict[str, Any]], state_dir: Path | None,
) -> tuple[dict[str, Any], ...]:
    """Reserve durable IDs under a transaction shared by all helper processes.

    Parameters: rows - identified window records; state_dir - optional state root.
    Returns: records with committed numeric IDs; storage failures raise.
    """
    print(f"rows={rows} state_dir={state_dir}")
    path = cli_window_ids_path(state_dir).with_name("cli_window_id_ledger.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS ids "
                "(instance_id TEXT PRIMARY KEY, display_id INTEGER UNIQUE NOT NULL CHECK(display_id >= 0))"
            )
            if connection.execute("SELECT 1 FROM ids LIMIT 1").fetchone() is None:
                _seed_cli_window_ids(connection, state_dir)
            next_id = connection.execute("SELECT COALESCE(MAX(display_id), -1) + 1 FROM ids").fetchone()[0]
            for row in rows:
                stored = connection.execute(
                    "SELECT display_id FROM ids WHERE instance_id = ?", (row["instance_id"],)
                ).fetchone()
                if stored is None:
                    connection.execute(
                        "INSERT INTO ids(instance_id, display_id) VALUES (?, ?)",
                        (row["instance_id"], next_id),
                    )
                    row["display_id"] = next_id
                    next_id += 1
                else:
                    row["display_id"] = stored[0]
    finally:
        connection.close()
    result = tuple(rows)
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
