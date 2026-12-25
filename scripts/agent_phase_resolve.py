"""Names of agent phases, and the rules around the phase decision.

``src/lifecycle.rs`` decides the phase of a terminal.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pane_text import (  # Callers import every pane helper from this module.
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_draft_text,
    live_text_box_has_draft,
    live_text_box_present,
    pane_awaits_background_agents,
    pane_completed_footer,
    pane_has_active_goal,
    pane_turn_completed,
    pane_turn_in_progress,
    strip_live_text_box_draft,
)
from stale_pane_monitor import (
    INTERRUPTED_RUN_PHASE,
    STOPPED_RUN_PHASE,
    parse_iso_timestamp,
)

PHASE_INIT = "INIT"
PHASE_RUNNING = "RUNNING"
PHASE_ATTN = "ATTN"
PHASE_DONE = "DONE"
PHASE_DRAFT = "DRAFT"
PHASE_STOPPED = STOPPED_RUN_PHASE
PHASE_INTERRUPTED = INTERRUPTED_RUN_PHASE

# RUNNING reasons, named so consumers can tell *positive* run evidence from the
# change-inferred kind. The positive two saw the run itself: the CLI's in-flight
# footer, or a tracker-recorded turn writing to the pane. The others infer a run
# from the pane merely changing, which a session restore also does while it
# repaints its resumed transcript.
REASON_IN_FLIGHT_FOOTER = "in-flight-footer"
REASON_ACTIVE_TURN_PANE_WRITE = "active-turn-pane-write"
REASON_RECENT_PANE_ACTIVITY = "recent-pane-activity"
POSITIVE_RUN_EVIDENCE_REASONS = frozenset(
    {REASON_IN_FLIGHT_FOOTER, REASON_ACTIVE_TURN_PANE_WRITE}
)


@dataclass(frozen=True)
class LifecycleDecision:
    """Resolved phase together with the evidence that won precedence."""

    phase: str
    reason: str


def require_task_start(
    decision: LifecycleDecision, *, kind: str, active_turn: bool,
    task_seen: bool = False,
) -> LifecycleDecision:
    """Distinguish Codex initialization from an idle or completed task.

    Parameters: decision - resolved pane lifecycle; kind - agent runtime;
        active_turn - tracker flag set by the task-start event;
        task_seen - native or observed evidence of an earlier task in this pane.
    Returns: initialization before the first task, or the confirmed lifecycle.
    """
    print(f"decision={decision} kind={kind} active_turn={active_turn} task_seen={task_seen}")
    result = decision
    if kind == "codex" and not active_turn:
        if (not task_seen and decision.phase in {PHASE_RUNNING, PHASE_DONE}
                and decision.reason not in {
                    "completed-footer", "completed-hook", "rate-limit-reset",
                }):
            result = LifecycleDecision(PHASE_INIT, "awaiting-task-start")
        elif decision.phase == PHASE_RUNNING:
            result = LifecycleDecision(PHASE_DONE, "awaiting-task-start")
    print(result)
    return result


DEFAULT_IDLE_DONE_THRESHOLD_SECONDS = 0.75
DEFAULT_INACTIVE_DONE_SECONDS = 120.0


def resolve_last_activity_at(
    record: dict[str, Any],
    *,
    now: datetime,
    tmux_last_write_at: datetime | None = None,
    default_to_now: bool = True,
) -> datetime | None:
    """Pick the newest activity timestamp for elapsed-time rendering.

    Args:
        record: Tracker agent record or registry row.
        now: Reference clock.
        tmux_last_write_at: Last observed pane write, when known.
        default_to_now: When True (the display default) an unknown activity
            instant renders as *now*. Phase resolution passes False instead:
            "nothing is known yet" is not evidence that the agent is working,
            and treating it as such made every terminal read RUNNING for a tick
            after a monitor restart, which started a timer for no reason.

    Returns:
        The newest known instant; ``now`` or None when nothing is known,
        depending on ``default_to_now``.
    """
    candidates: list[datetime] = []
    if tmux_last_write_at is not None:
        candidates.append(tmux_last_write_at.astimezone(timezone.utc))
    candidates.extend(
        value
        for value in (
            parse_iso_timestamp(record.get("active_started_at")),
            parse_iso_timestamp(record.get("ended_at")),
            parse_iso_timestamp(record.get("started_at")),
            parse_iso_timestamp(record.get("last_opened_at")),
        )
        if value is not None
    )
    if candidates:
        return max(candidates)
    return now.astimezone(timezone.utc) if default_to_now else None


def run_phase_is_active(phase: Any) -> bool:
    """Tell whether a published phase still accrues run time.

    An attention pulse means the agent stopped to ask, so only RUNNING counts.
    Parameters: phase - published phase name or None.
    Returns: True while the agent works.
    """
    result = str(phase or "").strip().upper() == PHASE_RUNNING
    print(result, file=sys.stderr)
    return result
