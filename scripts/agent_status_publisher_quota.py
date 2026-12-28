"""agent_status_publisher.py - apply provider quota and user-input waits to a terminal's phase."""
from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from agent_phase_resolve import LifecycleDecision, PHASE_ATTN, require_task_start
from antigravity_status import antigravity_footer_model
from opencode_status import session_wait
from rate_limit_timer import (
    provider_quota_exhausted,
    timer_for_kind,
    uses_session_quota,
)


@dataclass(frozen=True)
class _WaitView:
    """A terminal's phase after provider quota and native questions apply."""

    decision: LifecycleDecision
    limited: bool
    reset_at: datetime | None
    provider_exhausted: bool
    running_before_quota: bool
    idle_phase: str


def _terminal_model(poll: _EntryPoll, reg: dict[str, Any], pane: _PaneSample) -> str:
    """Read the Antigravity model shown in the footer, held across redraws.

    Parameters: poll - shared poll inputs; reg - registry row; pane - pane sample.
    Returns: the displayed model, or empty for other providers.
    """
    model = ""
    if pane.kind == "antigravity":
        # A picker or redraw can temporarily hide the footer. Never carry
        # the prior selection into a different session reusing this name.
        identity = (reg.get("id"), poll.session_starts.get(pane.tmux_name))
        model = antigravity_footer_model(pane.text)
        if not model and pane.previous.get("antigravity_identity") == identity:
            model = pane.previous.get("antigravity_model", "")
        poll.pane_store[pane.tmux_name].update(antigravity_identity=identity, antigravity_model=model)
    return model


def _idle_account_wait(
    pane: _PaneSample, provider_exhausted: bool, running: bool, previous_reset: str | None, now: datetime,
) -> bool:
    """Identify account deadlines that have no session work to count down.

    Parameters: pane - current terminal sample; provider_exhausted - provider-wide block;
        running - submitted turn or live work before quota was applied;
        previous_reset - saved deadline before the poll; now - poll time.
    Returns: whether to suppress a poller-only deadline.
    """
    print(f"pane=<private> provider_exhausted={provider_exhausted} running={running} "
          f"previous_reset={previous_reset} now={now}", file=sys.stderr)
    idle = not running and not provider_exhausted
    if pane.kind == "claude" and not running:
        # Scrolling can hide a working footer. Only carry a previously observed wait.
        previous = parse_iso_timestamp(previous_reset)
        idle = previous is None or previous <= now or not _footer_hidden(pane.text)
    print(idle, file=sys.stderr)
    return idle


def _quota_wait(
    poll: _EntryPoll, reg: dict[str, Any], pane: _PaneSample, turn: _TurnView, evidence: _PhaseEvidence,
    model: str, codex_instance: str, reset_at: datetime | None,
) -> _WaitView:
    """Apply the selected model's quota pool to a terminal's phase.

    Parameters: poll - shared poll inputs; reg - registry row; pane - pane sample; turn - effective turn;
        evidence - settled phase; model - displayed model; codex_instance - account; reset_at - queued reset.
    Returns: the phase with its rate-limit wait and quota facts.
    """
    print(
        f"poll=<private> reg=<private> pane=<private> turn=<private> evidence=<private> "
        f"model={model} codex_instance={codex_instance} reset_at={reset_at}", file=sys.stderr,
    )
    decision = evidence.decision
    quota_model = model or _session_model_for_quota(turn.agent if isinstance(turn.agent, dict) else None, reg)
    limit_timer = (
        timer_for_kind(
            pane.kind,
            instance=codex_instance,
            status=poll.rate_limit_status,
            now=poll.reference.timestamp(),
            model=quota_model,
        )
        if poll.rate_limit_status is not None
        and not uses_session_quota(pane.kind, poll.rate_limit_status)
        else None
    )
    pool = (pane.kind, quota_model if pane.kind == "antigravity" else "")
    if limit_timer is not None and pool not in poll.provider_limits:
        poll.provider_limits[pool] = provider_quota_exhausted(
            pane.kind, poll.rate_limit_status, poll.reference.timestamp(),
            registered_codex=poll.registered_codex, model=quota_model,
        )
    running_before_quota = running_for_handoff(decision, pane.kind, turn.active)
    provider_exhausted = poll.provider_limits.get(pool, False)
    # The resolver writes the account deadline into the same mutable pane record.
    previous_reset = pane.previous.get("queued_reset_at")
    ordinary = decision
    task_seen = bool(evidence.hook_start or evidence.hook_end or pane.previous.get("ready_run_seen")
                     or evidence.confirmed_completion or pane.previous.get("display_run_started_at"))
    decision, reset_at = resolve_provider_wait(
        decision, pane_text=pane.text, reset_at=reset_at,
        previous_pane=pane.previous, pane_state=poll.pane_store.setdefault(pane.tmux_name, {}),
        limit_timer=limit_timer, now=poll.reference,
        native_turn_active=bool(turn.active and (turn.agent or {}).get("active_turn_id")),
    )
    if pane.kind == "opencode":
        decision, reset_at, provider_exhausted = session_wait(
            reg, decision, poll.reference, provider_exhausted, reset_at,
        )
    limited = decision.phase == "RATE"
    decision = require_task_start(decision, kind=pane.kind, active_turn=turn.active, task_seen=task_seen)
    # Keep the account event for speech, without displaying a countdown
    # on a pane that has no work waiting for that account.
    idle_phase = ""
    if decision.reason == "rate-limit-poller" and _idle_account_wait(
        pane, provider_exhausted, running_before_quota, previous_reset, poll.reference,
    ):
        idle_phase = require_task_start(
            ordinary, kind=pane.kind, active_turn=turn.active, task_seen=task_seen,
        ).phase
        reset_at = None
        poll.pane_store[pane.tmux_name].pop("queued_reset_at", None)
    result = _WaitView(
        decision=decision, limited=limited, reset_at=reset_at, provider_exhausted=provider_exhausted,
        running_before_quota=running_before_quota, idle_phase=idle_phase,
    )
    print(result, file=sys.stderr)
    return result


def _user_input_wait(poll: _EntryPoll, pane: _PaneSample, turn: _TurnView, wait: _WaitView) -> _WaitView:
    """Give an open question or native input request priority over quota waits.

    Parameters: poll - shared poll inputs; pane - pane sample; turn - effective turn; wait - quota view.
    Returns: the attention phase while the user must answer, else the same view.
    """
    # A resumed native review clears even without a capture. A pane-only
    # question can stay open while native status keeps reporting working.
    awaiting_answer = pane_awaits_answer(
        pane.kind, pane.text,
        bool(pane.previous.get("awaiting_user_answer") and not pane.previous.get("native_review")),
        turn.native_state,
    )
    poll.pane_store[pane.tmux_name]["native_review"] = turn.native_state == "reviewing"
    poll.pane_store[pane.tmux_name]["awaiting_user_answer"] = awaiting_answer
    native_input_wait = (pane.kind == "opencode" and turn.active
                         and bool((turn.agent or {}).get("opencode_input_requests")))
    if awaiting_answer or native_input_wait:
        wait = replace(
            wait, decision=LifecycleDecision(PHASE_ATTN, AWAITING_USER_ANSWER), limited=False, reset_at=None,
        )
        poll.pane_store[pane.tmux_name]["rate_wait_active"] = False
    return wait
