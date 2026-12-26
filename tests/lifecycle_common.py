"""Phase decision for one terminal, as tests describe it."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import acc_native
from agent_phase_resolve import (
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS, DEFAULT_INACTIVE_DONE_SECONDS, LifecycleDecision,
)
from agent_status_publisher import lifecycle_turn
from pane_text import pane_screen


def resolve_lifecycle_decision(
    *, alive: bool, active_turn: bool = False, agent: dict[str, Any] | None = None, pane_text: str = "",
    last_activity_at: datetime | None = None, pane_write_at: datetime | None = None,
    now: datetime | None = None, attention: bool = False, attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
) -> LifecycleDecision:
    """Ask the native library for the phase of a terminal.

    Parameters: alive - terminal exists; active_turn - turn is open; agent - tracker record; pane_text - capture;
        last_activity_at - last activity; pane_write_at - last terminal change; now - sample time;
        attention - question reported; attention_pulse_at - its time; idle_done_threshold_seconds - idle limit;
        inactive_done_seconds - limit without a text box.
    Returns: the phase and its rule.
    """
    print(f"alive={alive} active_turn={active_turn} agent={agent} pane_length={len(pane_text)} now={now}")
    reference = now or datetime.now(timezone.utc)
    times = {"activity": last_activity_at, "written": pane_write_at,
             "attention": (attention_pulse_at or reference) if attention else None}
    answer = acc_native.call(
        logging.getLogger(__name__), "lifecycle",
        terminal={
            "alive": alive, "kind": "", "now": reference.isoformat(), "screen": pane_screen(pane_text),
            "turn": lifecycle_turn(agent, active=active_turn),
            "idle_seconds": idle_done_threshold_seconds, "inactive_seconds": inactive_done_seconds,
            **{name: moment.isoformat() if moment else None for name, moment in times.items()},
        },
    )
    result = LifecycleDecision(answer["phase"], answer["reason"])
    print(result)
    return result


def resolve_lifecycle_phase(**terminal: Any) -> str:
    """Ask the native library for the phase alone.

    Parameters: terminal - arguments of `resolve_lifecycle_decision`.
    Returns: the phase.
    """
    print(f"terminal={sorted(terminal)}")
    result = resolve_lifecycle_decision(**terminal).phase
    print(result)
    return result
