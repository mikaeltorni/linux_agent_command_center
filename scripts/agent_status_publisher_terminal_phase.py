"""agent_status_publisher.py - reconcile pane, hook and native evidence into one phase."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from agent_phase_resolve import (
    LifecycleDecision,
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    live_text_box_has_draft,
    pane_awaits_background_agents,
    pane_completed_footer,
    resolve_lifecycle_decision,
)
from antigravity_status import ACTIVE as ANTIGRAVITY_WORKING
from agent_work_history import run_evidence_survives_startup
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


def _tracked_phase(
    poll: _EntryPoll, pane: _PaneSample, turn: _TurnView, note_id: str,
) -> LifecycleDecision:
    """Decide the phase from the tracker, keeping a native Codex turn running.

    Parameters: poll - shared poll inputs; pane - pane sample; turn - effective turn; note_id - attention key.
    Returns: the decision before finish hooks and native provider states apply.
    """
    pulse_at = poll.pulses.get(note_id) if note_id else None
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=turn.active,
        agent=turn.agent if isinstance(turn.agent, dict) else None,
        pane_text=pane.text,
        last_activity_at=turn.observed_activity,
        pane_write_at=pane.written_at,
        now=poll.reference,
        attention=pulse_at is not None,
        attention_pulse_at=pulse_at,
        idle_done_threshold_seconds=poll.idle_done_seconds,
        inactive_done_seconds=poll.inactive_done_seconds,
    )
    if (
        pane.kind == "codex"
        and turn.active
        and (decision.reason != "completed-footer" or (turn.agent or {}).get("active_turn_id"))
        and decision.phase not in {PHASE_RUNNING, PHASE_STOPPED, PHASE_INTERRUPTED}
    ):
        # A native JSONL turn owns the run through task_complete/abort;
        # historical footers and redraws cannot end it. Without a bound
        # turn id, retain the final-footer fallback for missed Stop hooks.
        decision = LifecycleDecision(PHASE_RUNNING, "active-turn-hook")
    return decision


def _settle_startup_paint(
    decision: LifecycleDecision, turn: _TurnView, session_started_at: datetime | None,
) -> LifecycleDecision:
    """Stop a new terminal's own first paint from reading as a running agent.

    Parameters: decision - phase so far; turn - effective turn; session_started_at - terminal creation time, or None when unknown.
    Returns: DONE when the last pane change is only startup paint, otherwise the decision unchanged.
    """
    print(f"decision={decision} turn={object.__repr__(turn)} session_started_at={session_started_at}")
    # Age is measured at the last change, not now: a setup screen that stays
    # still must not become a run once the startup window has passed.
    if decision.phase == PHASE_RUNNING and not run_evidence_survives_startup(
        decision.reason,
        active_turn=turn.active,
        session_started_at=session_started_at,
        now=turn.observed_activity,
    ):
        decision = LifecycleDecision(PHASE_DONE, "startup-paint")
    print(decision)
    return decision


def _finish_hook_phase(
    decision: LifecycleDecision, pane: _PaneSample, reference: datetime,
    hook_end: datetime | None, hook_ended: bool,
) -> LifecycleDecision:
    """Let a native finish hook supersede inferred activity.

    Parameters: decision - phase so far; pane - pane sample; reference - poll clock; hook_end - finish
        instant; hook_ended - whether that finish closed the tracked turn.
    Returns: the decision after applying the finish hook.
    """
    hook_just_ended = hook_ended and 0 <= (reference - hook_end).total_seconds() <= 10
    if (
        hook_just_ended
        and decision.reason in {
            "recent-pane-activity", "empty-prompt-grace", "inactive-shell-grace",
        }
    ):
        # A native end event supersedes inferred activity grace, while
        # current spinners, drafts, attention, and blocked states still win.
        decision = LifecycleDecision(PHASE_DONE, "completed-hook")
    if (
        hook_ended and decision.reason == "in-flight-footer"
        and not (pane.kind == "claude" and pane_awaits_background_agents(pane.text))
    ):
        # A finished turn can leave its last spinner frame on screen. Claude's
        # Stop hook also fires while its background agents are still running.
        if live_text_box_has_draft(pane.text):
            decision = LifecycleDecision(PHASE_DRAFT, "completed-hook-with-draft")
        elif pane.kind == "vibe" and hook_just_ended:
            decision = LifecycleDecision(PHASE_DONE, "completed-hook")
    return decision


def _native_turn_phase(decision: LifecycleDecision, turn: _TurnView) -> LifecycleDecision:
    """Let OpenCode and Antigravity's own turn state override the inferred phase.

    Parameters: decision - phase so far; turn - effective turn.
    Returns: the decision after applying native provider state.
    """
    if decision.phase not in {PHASE_INTERRUPTED, PHASE_STOPPED}:
        if turn.opencode_turn and decision.phase in {PHASE_RUNNING, PHASE_DONE, PHASE_DRAFT}:
            if turn.active:
                decision = LifecycleDecision(PHASE_RUNNING, "opencode-native-turn")
            elif decision.phase == PHASE_RUNNING:
                decision = LifecycleDecision(PHASE_DONE, "opencode-native-end")
        if turn.native_state in ANTIGRAVITY_WORKING:
            decision = LifecycleDecision(PHASE_RUNNING, "antigravity-native-turn")
        elif turn.native_state in {"idle", "error"} and decision.phase == PHASE_RUNNING:
            decision = LifecycleDecision(PHASE_DONE, "antigravity-native-end")
    return decision


def _terminal_phase(
    poll: _EntryPoll, pane: _PaneSample, turn: _TurnView, note_id: str, reset_at: datetime | None,
) -> _PhaseEvidence:
    """Reconcile the tracked phase with footer, hook and native completion proof.

    Parameters: poll - shared poll inputs; pane - pane sample; turn - effective turn; note_id - attention
        key; reset_at - queued rate-limit reset.
    Returns: the settled decision and its completion evidence.
    """
    decision = _tracked_phase(poll, pane, turn, note_id)
    decision = _settle_startup_paint(
        decision, turn, poll.session_starts.get(pane.tmux_name)
    )
    completed_footer = pane_completed_footer(pane.text)
    confirmed_completion = parse_iso_timestamp(pane.previous.get("ready_completed_at"))
    hook_start = parse_iso_timestamp((turn.agent or {}).get("active_started_at"))
    completed_stale_hook = (
        confirmed_completion is not None and hook_start is not None
        and hook_start <= confirmed_completion
    )
    new_footer = bool(completed_footer) and completed_footer != pane.previous.get("ready_footer_last")
    if (
        (not turn.active or completed_stale_hook)
        and (
            (pane.previous.get("ready_run_seen") and new_footer)
            or pane.previous.get("ready_completed_at")
        )
        and (completed_footer or (confirmed_completion and reset_at is None))
        and decision.phase not in {PHASE_STOPPED, PHASE_INTERRUPTED, PHASE_DRAFT, PHASE_ATTN}
        and decision.reason != "in-flight-footer"
    ):
        # A proven finish survives a scrolled-away footer and idle redraws;
        # a fresh countdown, spinner, new hook, draft, or attention takes priority.
        decision = LifecycleDecision(PHASE_DONE, "completed-footer")
    hook_end = parse_iso_timestamp((turn.agent or {}).get("active_completed_at"))
    hook_ended = (
        not turn.active and hook_end is not None
        and (hook_start is None or hook_end >= hook_start)
    )
    decision = _finish_hook_phase(decision, pane, poll.reference, hook_end, hook_ended)
    decision = _native_turn_phase(decision, turn)
    return _PhaseEvidence(
        decision=decision, completed_footer=completed_footer, new_footer=new_footer,
        completed_stale_hook=completed_stale_hook, confirmed_completion=confirmed_completion,
        hook_start=hook_start, hook_end=hook_end, hook_ended=hook_ended,
    )
