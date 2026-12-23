"""agent_status_publisher.py - carry each terminal's completion proof across restarts."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from stale_pane_monitor import parse_iso_timestamp


def _restore_readiness(pane_store: dict[str, dict[str, Any]], registered: dict[str, str], base: Path) -> None:
    """Drop panes of replaced sessions and reload saved readiness for missing ones.

    Parameters: pane_store - mutable per-pane facts; registered - session IDs by tmux name;
        base - tracker state directory.
    Returns: None.
    """
    for name in tuple(pane_store):
        if (name not in registered
                or pane_store[name].get("session_id", registered[name]) != registered[name]):
            del pane_store[name]
    missing = registered.keys() - pane_store.keys() - {""}
    if missing:
        previous = read_status_snapshot(snapshot_path(base))
        saved = previous.get("readiness") or {}
        for name in missing:
            row = saved.get(name) if isinstance(saved, dict) else None
            row = row if isinstance(row, dict) else {}
            if row.get("session_id", registered[name]) != registered[name]:
                continue
            readiness = {key: row[key] for key in READINESS_FIELDS if key in row}
            if not readiness.get("ready_completed_at") and "session_id" not in row:
                # Older publishers exposed hook-only proof in the live row
                # without copying it to the readiness record.
                entry = (previous.get("by_tmux") or {}).get(name) or {}
                if parse_iso_timestamp(entry.get("ready_completed_at")) is not None:
                    readiness["ready_completed_at"] = entry["ready_completed_at"]
            if readiness:
                pane_store[name] = {**readiness, "session_id": registered[name]}
        restored = sum(name in pane_store for name in missing)
        if restored:
            logger.info("restored readiness state sessions=%d", restored)


def _record_readiness(
    snapshot: dict[str, Any], registered: dict[str, str], pane_store: dict[str, dict[str, Any]],
) -> None:
    """Store each registered session's readiness in the snapshot.

    Parameters: snapshot - mutable status snapshot; registered - session IDs by tmux name;
        pane_store - mutable per-pane facts.
    Returns: None.
    """
    # A boot poll can run before the terminals are reopened. Keep completion
    # proof for registered conversations even while their live rows are absent.
    snapshot["readiness"] = {}
    for name, session_id in registered.items():
        pane = pane_store.get(name)
        if pane is None:
            continue
        if name not in snapshot["by_tmux"]:
            # Drop in-flight evidence from the old process.
            completed_at = pane.get("ready_completed_at")
            if not completed_at:
                del pane_store[name]
                continue
            pane = pane_store[name] = {"ready_completed_at": completed_at}
        pane["session_id"] = session_id
        snapshot["readiness"][name] = {
            "session_id": session_id,
            **{key: pane.get(key) for key in READINESS_FIELDS},
        }
