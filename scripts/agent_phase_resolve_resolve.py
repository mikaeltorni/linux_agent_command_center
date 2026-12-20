"""scripts/agent_phase_resolve.py — resolve slice.
"""
from __future__ import annotations
import sys


import re
from datetime import datetime, timezone
from typing import Any

from acc_logging_utils import get_logger, log_call
from stale_pane_monitor import (
    interruption_has_resumed,
    INTERRUPTED_RUN_PHASE,
    STOPPED_RUN_PHASE,
    pane_run_phase,
)




def parse_iso_timestamp(value: object) -> datetime | None:
    """Parse ISO timestamps into timezone-aware UTC datetimes."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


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


def resolve_blocked_phase(
    agent: dict[str, Any] | None,
    *,
    pane_text: str = "",
) -> str | None:
    """Return STOPPED/INTERRUPTED when published or pane UI reports a block.

    Parameters: agent - tracker record; pane_text - capture for current banner verification.
    Returns: blocked phase; native aborts persist until a newer start, while pane-only banners clear after resumed output.
    """
    print(f"agent={agent} pane_text={pane_text}")
    record = agent or {}
    published = str(record.get("run_phase") or "").strip().upper()
    live = pane_run_phase(pane_text) if pane_text else None
    live_phase = live[0] if live else None

    if parse_iso_timestamp(record.get("native_interrupted_at")) and not interruption_has_resumed(record):
        # The native aborted end owns this turn even while history is visible
        # or tmux capture is unavailable. Only a newer start releases it.
        print(PHASE_INTERRUPTED)
        return PHASE_INTERRUPTED
    if interruption_has_resumed(record):
        if published == PHASE_INTERRUPTED:
            published = ""
        if live_phase == PHASE_INTERRUPTED:
            live_phase = None

    if published == PHASE_INTERRUPTED:
        if pane_text:
            if live_phase == PHASE_INTERRUPTED:
                print(PHASE_INTERRUPTED)
                return PHASE_INTERRUPTED
        else:
            print(PHASE_INTERRUPTED)
            return PHASE_INTERRUPTED
    if published == PHASE_STOPPED:
        # Published STOPPED holds while ACC has not cleared it; pane may lag.
        if not pane_text or live_phase in (None, PHASE_STOPPED):
            print(PHASE_STOPPED)
            return PHASE_STOPPED
    if live_phase in (PHASE_INTERRUPTED, PHASE_STOPPED):
        print(live_phase)
        return live_phase
    print(None)
    return None


@log_call(logger)
def resolve_lifecycle_decision(
    *,
    alive: bool,
    active_turn: bool = False,
    agent: dict[str, Any] | None = None,
    pane_text: str = "",
    last_activity_at: datetime | None = None,
    pane_write_at: datetime | None = None,
    now: datetime | None = None,
    attention: bool = False,
    attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    empty_prompt_done_grace_seconds: float = (
        DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS
    ),
) -> LifecycleDecision:
    """Resolve one agent terminal's lifecycle phase and winning evidence.

    Thin wrapper delegating to _resolve_lifecycle_decision_impl.
    Parameters: alive, active_turn, agent, pane_text, last_activity_at, pane_write_at, now, attention, attention_pulse_at, idle_done_threshold_seconds, inactive_done_seconds, empty_prompt_done_grace_seconds.
    Returns: the _resolve_lifecycle_decision_impl result.
    """
    print(f"alive={alive}, active_turn={active_turn}, agent={agent}, pane_text={pane_text}, last_activity_at={last_activity_at}, pane_write_at={pane_write_at}, now={now}, attention={attention}, attention_pulse_at={attention_pulse_at}, idle_done_threshold_seconds={idle_done_threshold_seconds}, inactive_done_seconds={inactive_done_seconds}, empty_prompt_done_grace_seconds={empty_prompt_done_grace_seconds}", file=sys.stderr)
    _result = _resolve_lifecycle_decision_impl(alive=alive, active_turn=active_turn, agent=agent, pane_text=pane_text, last_activity_at=last_activity_at, pane_write_at=pane_write_at, now=now, attention=attention, attention_pulse_at=attention_pulse_at, idle_done_threshold_seconds=idle_done_threshold_seconds, inactive_done_seconds=inactive_done_seconds, empty_prompt_done_grace_seconds=empty_prompt_done_grace_seconds)
    print(_result, file=sys.stderr)
    return _result

def _resolve_lifecycle_decision_impl(
    *,
    alive: bool,
    active_turn: bool = False,
    agent: dict[str, Any] | None = None,
    pane_text: str = "",
    last_activity_at: datetime | None = None,
    pane_write_at: datetime | None = None,
    now: datetime | None = None,
    attention: bool = False,
    attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    empty_prompt_done_grace_seconds: float = (
        DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS
    ),
) -> LifecycleDecision:
    """Resolve one agent terminal's lifecycle phase and winning evidence.

    Precedence: dead → DONE; blocked INTERRUPTED/STOPPED; in-flight turn footer
    → RUNNING; active turn with unsent composer text → RUNNING;
    unanswered ATTN (unless this terminal holds a typed draft);
    idle typed draft → DRAFT; fresh activity → RUNNING; empty live prompt → DONE;
    quiet active turn → RUNNING; otherwise DONE after inactive grace.

    The attention pulse deliberately sits below the two terminal-local signals:
    the pulse is raised per project, so it cannot distinguish the agent that
    actually asked from its siblings, while the footer and the input box
    describe this terminal alone.

    Args:
        alive: Whether the run still has a live turn or backing tmux session.
        active_turn: Tracker ``active_turn`` flag.
        agent: Tracker agent dict (for published ``run_phase``).
        pane_text: Live pane capture for blocked/draft/prompt detection.
        last_activity_at: Newest tracker or pane activity instant, or None when
            nothing has been observed yet (treated as idle, never as activity).
        pane_write_at: Last observed tmux pane write, if any.
        now: Reference clock; defaults to UTC now.
        attention: Whether an in-TTL attention pulse is active for this
            terminal's project. Ignored while the pane shows an in-flight turn
            or a typed draft.
        attention_pulse_at: Newest pulse instant when known.
        idle_done_threshold_seconds: Seconds without activity before short idle.
        inactive_done_seconds: Inactive-shell grace, or ``None`` to disable.
        empty_prompt_done_grace_seconds: Sustained quiet required before an idle
            run showing an empty prompt is reported DONE. Must span more than
            one monitor tick or busy runs flap DONE/RUNNING every tick.

    Returns:
        Immutable phase/reason decision. The reason is intentionally stable so
        snapshots and transition logs can explain a color without pane dumps.
    """
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    if not alive:
        return LifecycleDecision(PHASE_DONE, "session-dead")
    blocked = resolve_blocked_phase(agent, pane_text=pane_text)
    if blocked is not None:
        return LifecycleDecision(blocked, "blocked-state")
    # An attention pulse is *project*-scoped evidence: the notify side-channel
    # only knows the cwd/project of the hook that fired, so one agent's question
    # raises a pulse for every linked terminal of that project. It therefore
    # must never overrule this terminal's own on-screen state — otherwise a
    # whole workspace of siblings turns ATTN orange while they keep working.
    completed_at = parse_iso_timestamp((agent or {}).get("active_completed_at"))
    attention_active = attention and not (
        attention_pulse_at is not None
        and (
            (pane_write_at is not None and pane_write_at > attention_pulse_at)
            or (completed_at is not None and completed_at >= attention_pulse_at)
        )
    )
    # Codex keeps the live composer below a historical viewport. Its text
    # and old spinners are browsing evidence, not current agent output.
    if (
        not active_turn
        and re.search(r"^\s*↓ Back to bottom · esc\s*$", pane_text, re.MULTILINE)
        and not live_text_box_has_draft(pane_text)
    ):
        return LifecycleDecision(PHASE_DONE, "history-viewport")
    if pane_turn_in_progress(pane_text):
        # Positive on-screen evidence beats every change-inferred heuristic
        # below: the CLI only paints this footer while a turn is in flight, and
        # a quiet spinner must not decay to DONE (or to DRAFT behind an
        # untouched placeholder).
        logger.debug(
            "pane footer shows an in-flight turn; forcing %s", PHASE_RUNNING
        )
        return LifecycleDecision(PHASE_RUNNING, REASON_IN_FLIGHT_FOOTER)
    if active_turn and live_text_box_has_draft(pane_text):
        # The composer remains editable during tools, thinking, and redraws.
        # Unsent follow-up text is subordinate to the current turn for every
        # harness; it becomes a draft phase only after that turn ends.
        logger.debug("active turn keeps running with unsent composer text")
        return LifecycleDecision(PHASE_RUNNING, "active-turn-with-draft")
    if attention_active and live_text_box_has_draft(pane_text):
        # Unsent text in this terminal's input box means the user is already
        # here composing; a sibling's question must not repaint it as an
        # unanswered one. Fall through to the draft/idle ladder below.
        logger.debug("attention pulse ignored: this terminal holds a typed draft")
        attention_active = False
    if attention_active:
        return LifecycleDecision(PHASE_ATTN, "attention-pulse")
    started_at = parse_iso_timestamp((agent or {}).get("active_started_at"))
    fresh_start = (
        started_at is not None
        and (reference - started_at).total_seconds()
        <= max(float(empty_prompt_done_grace_seconds), 0.0)
    )
    if active_turn and not fresh_start and pane_turn_completed(pane_text):
        return LifecycleDecision(PHASE_DONE, "completed-footer")
    if last_activity_at is None:
        # Nothing has ever been observed on this terminal (a fresh monitor
        # process, or a session whose tracker record is gone). Silence is not
        # activity: treat it as maximally idle so the phases below decide from
        # what is actually on screen instead of reporting a run nobody saw.
        idle_seconds = float("inf")
    else:
        idle_seconds = max(
            (reference - last_activity_at.astimezone(timezone.utc)).total_seconds(),
            0.0,
        )
    has_draft = live_text_box_has_draft(pane_text)
    box_present = live_text_box_present(pane_text)
    # Confirmed typing should not wait for a recent-output grace to expire.
    # Actual in-flight footers and blocked states still win above this point.
    if has_draft:
        return LifecycleDecision(PHASE_DRAFT, "typed-draft")
    if idle_seconds <= max(float(idle_done_threshold_seconds), 0.0):
        return LifecycleDecision(PHASE_RUNNING, REASON_RECENT_PANE_ACTIVITY)
    if box_present:
        # The prompt box is on screen while the agent works too, so a single
        # quiet sample is not the end of a run. Require sustained quiet before
        # calling it DONE (see the grace constant for why this must span more
        # than one monitor tick).
        if idle_seconds <= max(float(empty_prompt_done_grace_seconds), 0.0):
            return LifecycleDecision(PHASE_RUNNING, "empty-prompt-grace")
        return LifecycleDecision(PHASE_DONE, "settled-empty-prompt")
    if not active_turn:
        if (
            inactive_done_seconds is not None
            and max(float(inactive_done_seconds), 0.0) <= idle_seconds
        ):
            return LifecycleDecision(PHASE_DONE, "inactive-shell-timeout")
        return LifecycleDecision(PHASE_RUNNING, "inactive-shell-grace")
    if pane_write_at is None:
        return LifecycleDecision(PHASE_DONE, "active-turn-without-pane-write")
    return LifecycleDecision(PHASE_RUNNING, REASON_ACTIVE_TURN_PANE_WRITE)


def resolve_lifecycle_phase(
    *,
    alive: bool,
    active_turn: bool = False,
    agent: dict[str, Any] | None = None,
    pane_text: str = "",
    last_activity_at: datetime | None = None,
    pane_write_at: datetime | None = None,
    now: datetime | None = None,
    attention: bool = False,
    attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    empty_prompt_done_grace_seconds: float = (
        DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS
    ),
) -> str:
    """Resolve one agent terminal's phase, preserving the legacy string API.

    New publication code uses :func:`resolve_lifecycle_decision` so every color
    includes a diagnostic reason. Existing callers and integrations can keep
    consuming the phase-only helper without a compatibility change.
    """
    return resolve_lifecycle_decision(
        alive=alive,
        active_turn=active_turn,
        agent=agent,
        pane_text=pane_text,
        last_activity_at=last_activity_at,
        pane_write_at=pane_write_at,
        now=now,
        attention=attention,
        attention_pulse_at=attention_pulse_at,
        idle_done_threshold_seconds=idle_done_threshold_seconds,
        inactive_done_seconds=inactive_done_seconds,
        empty_prompt_done_grace_seconds=empty_prompt_done_grace_seconds,
    ).phase
