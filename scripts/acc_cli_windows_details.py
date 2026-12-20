"""scripts/acc_cli_windows.py — details slice.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any




def _snapshot_row_for_window(
    window: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Find the status row that belongs to one published CLI window.

    Parameters: window - one published window row; snapshot - agent status
        snapshot document.

    Returns: the matching status row, or an empty dict.
    """
    print(f"window={window} snapshot={snapshot}")
    by_note = snapshot.get("by_note_id") if isinstance(snapshot, Mapping) else None
    if not isinstance(by_note, Mapping):
        by_note = {}
    note = str(window.get("note_id") or window.get("instance_id") or "").strip()
    row = by_note.get(note) if note else None
    if isinstance(row, dict):
        print(row)
        return row
    for entry in snapshot.get("entries") or ():
        if not isinstance(entry, Mapping):
            continue
        identity = {
            str(entry.get("note_id") or ""),
            str(entry.get("tmux_name") or ""),
            str(entry.get("key") or ""),
        }
        if note and note in identity:
            found = dict(entry)
            print(found)
            return found
    print({})
    return {}


def _detail_line_for_window(
    display_id: int,
    window: Mapping[str, Any],
    snapshot_row: Mapping[str, Any],
) -> str:
    """Format one selected window, including its time estimate and observed skills.

    Parameters: display_id - the requested display id; window - published
        window fields, or an empty mapping when that id is not published;
        snapshot_row - matching status row, or an empty mapping.

    Returns: one detail line.
    """
    print(f"display_id={display_id} window={window} snapshot_row={snapshot_row}")
    estimate = snapshot_row.get("task_time_estimate")
    if not isinstance(estimate, Mapping):
        estimate = {}
    line = " ".join((
        f"id={display_id}",
        f"instance={window.get('instance_id') or ''}",
        f"note={window.get('note_id') or ''}",
        f"desktop={window.get('desktop')}",
        f"x={window.get('x')}",
        f"y={window.get('y')}",
        f"phase={snapshot_row.get('phase') or window.get('phase') or ''}",
        f"reason={snapshot_row.get('phase_reason') or ''}",
        f"tmux={snapshot_row.get('tmux_name') or window.get('tmux_name') or ''}",
        f"project={snapshot_row.get('project_path') or ''}",
        f"estimate={estimate.get('status') or 'unavailable'}",
        f"remaining_seconds={estimate.get('remaining_seconds')}",
        f"label={estimate.get('label') or ''}",
        f"skills={','.join(snapshot_row.get('loaded_skills') or [])}",
    ))
    print(line)
    return line


def format_selected_cli_window_details(
    display_ids: Iterable[int],
    windows: Iterable[Mapping[str, Any]] | None,
    snapshot: Mapping[str, Any] | None,
) -> str:
    """Describe every selected window with the details already published.

    Parameters: display_ids - requested display ids; windows - published
        window rows; snapshot - agent status snapshot, or None.

    Returns: one detail line per requested id.
    """
    print(f"display_ids={display_ids} windows={windows} snapshot={snapshot}")
    by_display: dict[int, Mapping[str, Any]] = {}
    for row in windows or ():
        if not isinstance(row, Mapping) or isinstance(row.get("display_id"), bool):
            continue
        try:
            number = int(row.get("display_id"))
        except (TypeError, ValueError):
            continue
        by_display.setdefault(number, row)
    document = snapshot if isinstance(snapshot, Mapping) else {}
    lines = []
    for number in display_ids:
        window = by_display.get(int(number), {})
        lines.append(
            _detail_line_for_window(
                int(number),
                window,
                _snapshot_row_for_window(window, document),
            )
        )
    text = "\n".join(lines) + ("\n" if lines else "")
    print(text)
    return text


def published_window_is_in_progress(row: Mapping[str, Any]) -> bool:
    """Return whether one published window is still a wait target.

    Parameters: row - one published CLI window row.

    Returns: False when the row explicitly says the window is not in progress.
    """
    print(f"row={row}")
    if "in_progress" in row and row.get("in_progress") is not None:
        result = bool(row.get("in_progress"))
        print(result)
        return result
    print(True)
    return True
