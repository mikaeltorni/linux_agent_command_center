"""agent_status_publisher.py — phase transition logging and publisher runtime metadata.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Mapping
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    require_task_start,
    strip_live_text_box_draft,
)




def publisher_runtime_metadata() -> dict[str, Any]:
    """Return observable identity for the code serving this snapshot."""
    current = {
        name: _source_digest(path) for name, path in _RUNTIME_SOURCE_PATHS.items()
    }
    sources = {
        name: {
            "path": str(_RUNTIME_SOURCE_PATHS[name]),
            "loaded_digest": _LOADED_RUNTIME_DIGESTS[name],
            "on_disk_digest": current[name],
            "current": bool(
                _LOADED_RUNTIME_DIGESTS[name]
                and current[name]
                and _LOADED_RUNTIME_DIGESTS[name] == current[name]
            ),
        }
        for name in sorted(_RUNTIME_SOURCE_PATHS)
    }
    return {
        "pid": os.getpid(),
        "started_at": _RUNTIME_STARTED_AT,
        "loaded_digest": _combined_digest(_LOADED_RUNTIME_DIGESTS),
        "on_disk_digest": _combined_digest(current),
        "source_current": all(row["current"] for row in sources.values()),
        "sources": sources,
    }


def _note_row_priority(row: dict[str, Any]) -> tuple[bool, bool]:
    """Rank a live run above idle duplicates in the published note index."""
    return (
        bool(row.get("run_active")) or row.get("phase") == PHASE_RUNNING,
        bool(str(row.get("tmux_name") or "").strip()),
    )
