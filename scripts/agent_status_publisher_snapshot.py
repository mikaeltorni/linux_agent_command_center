"""agent_status_publisher.py — status snapshot build/write/read.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from acc_logging_utils import get_logger, log_call
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
)




def build_status_snapshot(
    entries: list[AgentStatusEntry],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the published snapshot document from status entries.

    Args:
        entries: Derived status rows.
        now: Snapshot timestamp.

    Returns:
        Additive JSON document with ``entries``, ``by_note_id``, ``by_tmux``.
        When several entries link one note, the note index prefers a live run
        over a dead tracker duplicate regardless of entry order.
    """
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    rows = worktree_annotated_rows(entries, now=reference)
    by_note: dict[str, dict[str, Any]] = {}
    by_tmux: dict[str, dict[str, Any]] = {}
    for row in rows:
        note_id = str(row.get("note_id") or "").strip()
        tmux_name = str(row.get("tmux_name") or "").strip()
        if note_id:
            previous = by_note.get(note_id)
            if previous is None or _note_row_priority(row) > _note_row_priority(previous):
                by_note[note_id] = row
        if tmux_name:
            by_tmux[tmux_name] = row
    return {
        "updated_at": reference.astimezone(timezone.utc).isoformat(),
        "runtime": publisher_runtime_metadata(),
        "entries": rows,
        "by_note_id": by_note,
        "by_tmux": by_tmux,
    }


@log_call(logger)
def write_status_snapshot(
    snapshot: dict[str, Any],
    *,
    path: Path | None = None,
) -> Path:
    """Atomically write the status snapshot for consumers.

    Args:
        snapshot: Document from :func:`build_status_snapshot`.
        path: Destination path; defaults to tracker state dir.

    Returns:
        Path written.
    """
    target = path or snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, target)
    # Debug only: the monitor tick writes every second; avoid log spam.
    logger.debug(
        "agent_status_publisher: snapshot written path=%s entries=%s",
        target,
        len(snapshot.get("entries") or []),
    )
    return target


def read_status_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Load a published status snapshot; empty document when missing."""
    target = path or snapshot_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {"entries": [], "by_note_id": {}, "by_tmux": {}}
    if not isinstance(raw, dict):
        return {"entries": [], "by_note_id": {}, "by_tmux": {}}
    raw.setdefault("entries", [])
    raw.setdefault("by_note_id", {})
    raw.setdefault("by_tmux", {})
    return raw


def _get_outline_sync() -> KittyOutlineSync:
    """Return the process-wide Kitty outline sync, creating it on first use.

    Parameters: none.
    Returns: the process-wide KittyOutlineSync instance.
    """
    print("parameters=none")
    global _outline_sync
    if _outline_sync is None:
        _outline_sync = KittyOutlineSync(logger=_OutlineLoggerAdapter())
    result = _outline_sync
    print(object.__repr__(result))
    return result
