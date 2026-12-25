"""agent_status_publisher.py - reconcile pane, hook and native evidence into one phase."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import acc_native
from agent_phase_resolve import LifecycleDecision
from pane_text import pane_screen
from stale_pane_monitor import parse_iso_timestamp


@dataclass(frozen=True)
class _PhaseEvidence:
    """A terminal's phase with the completion evidence later stages reuse."""

    decision: LifecycleDecision
    completed_footer: str
    new_footer: bool
    completed_stale_hook: bool
    confirmed_completion: datetime | None
    hook_start: datetime | None
    hook_end: datetime | None
    hook_ended: bool


def _iso(moment: datetime | None) -> str | None:
    """Format a time for the native library.

    Parameters: moment - time or None.
    Returns: ISO text, or None.
    """
    print(f"moment={moment}")
    result = moment.isoformat() if moment is not None else None
    print(result)
    return result


def lifecycle_turn(agent: dict[str, Any] | None, *, active: bool, opencode: bool = False,
                   native_state: str | None = None) -> dict[str, Any]:
    """Select what the phase decision needs from a tracker record.

    Parameters: agent - tracker record or None; active - turn is open; opencode - OpenCode supplied the turn;
        native_state - state that Antigravity reports.
    Returns: the turn for the native library.
    """
    print(f"agent={object.__repr__(agent)} active={active} opencode={opencode} native_state={native_state}")
    record = agent or {}
    fields = {
        "run_phase": record.get("run_phase"),
        "started": record.get("active_started_at"),
        "completed": record.get("active_completed_at"),
        "native_interrupted": record.get("native_interrupted_at"),
        "interrupted": record.get("interrupted_at") or record.get("stopped_at"),
        "native_state": native_state,
    }
    result = {name: str(value or "") for name, value in fields.items()}
    result |= {"active": bool(active), "named": bool(record.get("active_turn_id")), "opencode": opencode}
    print(f"fields={len(result)}")
    return result


def _terminal_phase(
    poll: _EntryPoll, pane: _PaneSample, turn: _TurnView, note_id: str, reset_at: datetime | None,
) -> _PhaseEvidence:
    """Reconcile the tracked phase with footer, hook and native completion proof.

    Parameters: poll - shared poll inputs; pane - pane sample; turn - effective turn; note_id - attention
        key; reset_at - queued rate-limit reset.
    Returns: the settled decision and its completion evidence.
    """
    print(f"poll={object.__repr__(poll)} pane={object.__repr__(pane)} turn={object.__repr__(turn)} "
          f"note_id={note_id!r} reset_at={reset_at}")
    previous = pane.previous
    answer = acc_native.call(
        logging.getLogger(__name__), "lifecycle",
        terminal={
            "alive": True,
            "kind": pane.kind,
            "now": poll.reference.isoformat(),
            "screen": pane_screen(pane.text),
            "turn": lifecycle_turn(
                turn.agent, active=turn.active, opencode=bool(turn.opencode_turn), native_state=turn.native_state,
            ),
            "earlier": {
                "completed": str(previous.get("ready_completed_at") or ""),
                "run_seen": bool(previous.get("ready_run_seen")),
                "footer": previous.get("ready_footer_last"),
            },
            "activity": _iso(turn.observed_activity),
            "written": _iso(pane.written_at),
            "attention": _iso(poll.pulses.get(note_id) if note_id else None),
            "opened": _iso(poll.session_starts.get(pane.tmux_name)),
            "waits_for_reset": reset_at is not None,
            "idle_seconds": poll.idle_done_seconds,
            "inactive_seconds": poll.inactive_done_seconds,
        },
    )
    decision = LifecycleDecision(answer.pop("phase"), answer.pop("reason"))
    for name in ("confirmed_completion", "hook_start", "hook_end"):
        answer[name] = parse_iso_timestamp(answer[name])
    result = _PhaseEvidence(decision=decision, **answer)
    print(result)
    return result
