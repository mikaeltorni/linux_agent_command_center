"""tracker_sessions.py - source snapshots kept on transfer receivers."""
from __future__ import annotations

import sys
from typing import Any

_TRANSFER_SOURCE_FIELDS = (
    "id", "kind", "tmux_name", "project_path", "created_at", "copy_prompt", "launch_command",
    "observed_model", "observed_reasoning_effort", "thinking", "launch_env",
    "runtime_session_id", "pre_launch_runtime_session_id", "vibe_transcript_path", "transfer_source",
)


def _transfer_source_snapshot(source: dict[str, Any]) -> dict[str, Any]:
    """Copy the source fields needed to read its history after it is closed.

    Parameters: source - source registry row.
    Returns: a new row holding only history-related fields.
    """
    print(f"source_id={source.get('id')}", file=sys.stderr)
    result = {key: source[key] for key in _TRANSFER_SOURCE_FIELDS if key in source}
    print(f"result=<snapshot fields={len(result)}>", file=sys.stderr)
    return result


def attach_transfer_source(sessions: dict[str, Any], entry: dict[str, Any]) -> None:
    """Store the source snapshot on a receiver that is being recorded.

    Parameters: sessions - locked registry rows; entry - new receiver row, updated in place.
    Returns: None.
    """
    print(f"sessions={len(sessions)} entry_id={entry.get('id')}", file=sys.stderr)
    source_tmux = str(entry["launch_env"].get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    previous = sessions.get(entry["id"])
    saved = previous.get("transfer_source") if isinstance(previous, dict) else None
    source = next(
        (row for row in sessions.values()
         if source_tmux and isinstance(row, dict) and row.get("tmux_name") == source_tmux
         and row.get("id") != entry["id"]),
        None,
    )
    if source:
        entry["transfer_source"] = _transfer_source_snapshot(source)
    elif isinstance(saved, dict):
        entry["transfer_source"] = saved
    print(None, file=sys.stderr)


def remove_session_row(sessions: dict[str, Any], session_id: str) -> None:
    """Delete a row after refreshing the snapshot on every receiver linked to it.

    Parameters: sessions - locked registry rows; session_id - existing row to delete.
    Returns: None.
    """
    print(f"sessions={len(sessions)} session_id={session_id}", file=sys.stderr)
    source = sessions.pop(session_id)
    source_tmux = str(source.get("tmux_name") or "") if isinstance(source, dict) else ""
    for row in sessions.values():
        env = row.get("launch_env") if isinstance(row, dict) else None
        if source_tmux and isinstance(env, dict) and env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) == source_tmux:
            row["transfer_source"] = _transfer_source_snapshot(source)
    print(None, file=sys.stderr)
