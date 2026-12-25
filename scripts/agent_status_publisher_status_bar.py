"""agent_status_publisher.py — publishing the model status bar payload.
"""
from __future__ import annotations

import sys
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




def awaiting_finish_hooks(
    state: dict[str, Any], snapshot: dict[str, Any]
) -> dict[str, str]:
    """Identify voiced completions that may still receive a native end hook.

    Parameters: state - tracker lifecycle state; snapshot - observed phases and completion evidence.
    Returns: run tokens and turn start timestamps, most recent completion first.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)}", file=sys.stderr)
    agents = state.get("agents", {})
    retired = state.get("retired_end_hook_agents", {})
    completed = {
        row.get("run_token"): row.get("ready_completed_at")
        for row in snapshot.get("entries", [])
        if row.get("phase") == PHASE_DONE and row.get("phase_reason") in {"completed-footer", "settled-empty-prompt"}
    }
    pending = [
        (token, agent) for token, agent in {**retired, **agents}.items()
        if agent.get("voice") and (
            agent.get("session_completion_pending_hook")
            or (agent.get("active_turn") and token in completed)
        )
    ]
    pending.sort(
        key=lambda item: (
            item[1].get("active_completed_at") if item[1].get("session_completion_pending_hook")
            else completed.get(item[0])
        ) or item[1].get("active_started_at") or "",
        reverse=True,
    )
    result = {token: agent.get("active_started_at") or "" for token, agent in pending}
    print(result, file=sys.stderr)
    return result
