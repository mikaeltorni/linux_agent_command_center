"""agent_status_publisher.py - prove a terminal's work run, its ready cue and its run clock."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from agent_phase_resolve import (
    LifecycleDecision,
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_RUNNING,
    PHASE_STOPPED,
    pane_has_active_goal,
)
from agent_run_start import (
    resolve_display_run_started_at,
    resolve_paused_run_clock,
    resolve_run_started_at,
    run_phase_is_active,
)
from agent_status_publisher_vibe import vibe_completion
from agent_work_history import resolve_last_worked_at, run_evidence_survives_startup
from opencode_status import active_goal
from session_prompt_history import vibe_goal_for_session
from stale_pane_monitor import pane_model_at_capacity, parse_iso_timestamp


@dataclass(frozen=True)
class _CodexFooterRun:
    """Codex run evidence read from a footer clock advancing across polls."""

    working: bool
    observed: bool
    correct_start: bool
    started_at: Any


@dataclass(frozen=True)
class _RunRecord:
    """The turn's tracked bounds and the durable work history behind them."""

    active_turn: bool
    started_at: Any
    ended_at: Any
    observed_codex_footer: bool
    working_since: datetime | None
    last_worked_at: datetime | None


@dataclass(frozen=True)
class _RunClock:
    """The clock shown for a run, and the goal or capacity facts affecting it."""

    started_at: datetime | None
    paused_elapsed: int | None
    model_at_capacity: bool
    has_goal: bool


def _codex_footer_run(
    pane: _PaneSample, decision: LifecycleDecision, active_turn: bool,
    turn_started_at: Any, turn_ended_at: Any, prior_start: datetime | None, reference: datetime,
) -> _CodexFooterRun:
    """Infer a Codex run from its footer clock when the start hook is missing.

    Parameters: pane - pane sample; decision - current phase; active_turn - tracked turn flag;
        turn_started_at, turn_ended_at - hook times; prior_start - start in durable history; reference - poll clock.
    Returns: whether the run is proven and the start time to record.
    """
    # After a confirmed start, a missing timestamp can be recovered
    # from the footer clock advancing across two
    # samples; then hold that proof briefly across redraw gaps.
    recorded_start = parse_iso_timestamp(turn_started_at) if active_turn else None
    inferred_start = (
        reference - timedelta(seconds=pane.footer_elapsed)
        if decision.reason == "in-flight-footer"
        and pane.footer_advancing
        else None
    )
    completed_at = parse_iso_timestamp(turn_ended_at)
    # A hook without its start timestamp can leave a provisional
    # history start at the first poll. The live footer's elapsed
    # counter corrects that start once its progress proves it live.
    correct_observed_start = (
        inferred_start is not None
        and (
            prior_start is None
            or abs((prior_start - inferred_start).total_seconds()) > 2
        )
    )
    candidate_start = (
        inferred_start
        if correct_observed_start
        else prior_start or inferred_start
    )
    recent_progress = (
        pane.footer_progress_at is not None
        and (reference - pane.footer_progress_at).total_seconds()
        <= CODEX_FOOTER_PROGRESS_HOLD_SECONDS
    )
    observed_codex_footer = (
        decision.reason == "in-flight-footer"
        and isinstance(pane.footer_elapsed, int)
        and isinstance(pane.previous_footer_elapsed, int)
        and pane.footer_elapsed >= pane.previous_footer_elapsed
        and recent_progress
        and candidate_start is not None
        and (
            completed_at is None
            or candidate_start > completed_at
            or (
                pane.footer_progress_at is not None
                and pane.footer_progress_at > completed_at
            )
        )
    )
    correct_observed_start = (
        correct_observed_start
        and observed_codex_footer
        and recorded_start is None
    )
    observed_working = (
        (active_turn and recorded_start is not None)
        or observed_codex_footer
    )
    if observed_codex_footer and recorded_start is None:
        turn_started_at = candidate_start
        if correct_observed_start:
            logger.info(
                "Codex run start inferred from advancing footer session=%s",
                pane.tmux_name,
            )
    return _CodexFooterRun(
        working=observed_working, observed=observed_codex_footer,
        correct_start=correct_observed_start, started_at=turn_started_at,
    )


def _record_run(
    poll: _EntryPoll, reg: dict[str, Any], pane: _PaneSample, turn: _TurnView,
    evidence: _PhaseEvidence, wait: _WaitView,
) -> _RunRecord:
    """Fold one terminal's work state into the durable history.

    Parameters: poll - shared poll inputs; reg - registry row; pane - pane sample; turn - effective turn;
        evidence - completion evidence; wait - phase after quota and question waits.
    Returns: the turn bounds and recorded work times.
    """
    active_turn = turn.active
    decision = wait.decision
    # Fold this terminal's work state into the durable history *before*
    # building the row: the record it returns is what tells a restored
    # terminal when its agent last worked, which no live record survives a
    # reboot to answer.
    turn_started_at = (turn.agent or {}).get("active_started_at")
    turn_ended_at = (turn.agent or {}).get("active_completed_at")
    if pane.kind == "vibe" and active_turn and decision.phase == PHASE_DONE:
        finish = evidence.confirmed_completion if evidence.completed_stale_hook else vibe_completion(
            reg, turn.agent.get("active_turn_id") or "", evidence.hook_start, poll.reference,
        )
        if finish is not None:
            active_turn = False
            turn_ended_at = finish.isoformat()
    last_worked_at: datetime | None = None
    working_since: datetime | None = None
    observed_codex_footer = False
    correct_observed_start = False
    if poll.work_history is not None:
        # A session restore repaints its resumed transcript into the fresh
        # pane, which reads as a pane change and therefore as RUNNING. That
        # is not work: trust only positive run evidence until the terminal
        # has settled, or every restored window claims it worked just now.
        if pane.kind == "codex":
            footer_run = _codex_footer_run(
                pane, decision, active_turn, turn_started_at, turn_ended_at,
                poll.work_history.get(pane.tmux_name).working_since, poll.reference,
            )
            observed_working = footer_run.working
            observed_codex_footer = footer_run.observed
            correct_observed_start = footer_run.correct_start
            turn_started_at = footer_run.started_at
        else:
            observed_working = run_phase_is_active(
                decision.phase
            ) and run_evidence_survives_startup(
                decision.reason,
                active_turn=active_turn,
                session_started_at=poll.session_starts.get(pane.tmux_name),
                now=poll.reference,
            )
        if wait.limited or decision.reason == "completed-footer":
            # A missed Stop hook must not keep advancing the completion
            # identity and rearm every consumer's ready cue on each poll.
            observed_working = False
        work_record = poll.work_history.observe(
            pane.tmux_name,
            working=observed_working,
            turn_started_at=turn_started_at,
            turn_ended_at=turn_ended_at,
            correct_observed_start=correct_observed_start,
            now=poll.reference,
        )
        working_since = work_record.working_since
        last_worked_at = resolve_last_worked_at(
            work_record,
            turn_started_at=turn_started_at if active_turn else None,
            turn_ended_at=turn_ended_at,
        )
    return _RunRecord(
        active_turn=active_turn, started_at=turn_started_at, ended_at=turn_ended_at,
        observed_codex_footer=observed_codex_footer, working_since=working_since,
        last_worked_at=last_worked_at,
    )


def _ready_cue(
    poll: _EntryPoll, pane: _PaneSample, evidence: _PhaseEvidence,
    decision: LifecycleDecision, run: _RunRecord,
) -> datetime | None:
    """Track whether a proven run finished, and store the cue for later polls.

    Parameters: poll - shared poll inputs; pane - pane sample; evidence - completion evidence;
        decision - current phase; run - recorded run.
    Returns: when the finished run became ready, or None.
    """
    # A quiet prompt can briefly look DONE during launch or redraw. Only
    # an actual end hook or final footer after a proven run earns a glow.
    ready_run_seen = bool(pane.previous.get("ready_run_seen"))
    ready_stamp = parse_iso_timestamp(pane.previous.get("ready_completed_at"))
    # Claude rows record no turn start, so its live spinner proves the run.
    run_proven = run.observed_codex_footer or (
        pane.kind == "claude" and decision.reason == "in-flight-footer"
    ) or (
        run.active_turn and decision.phase == PHASE_RUNNING
        and parse_iso_timestamp(run.started_at) is not None
    )
    if decision.reason == "in-flight-footer":
        # The first spinner invalidates the prior finish immediately;
        # a fresh completion still needs advancing-clock proof below.
        ready_stamp = None
    if run_proven:
        ready_run_seen = True
        ready_stamp = None
    ready_completed_at = None
    if decision.phase == PHASE_DONE:
        hook_end = parse_iso_timestamp(run.ended_at)
        hook_start = parse_iso_timestamp(run.started_at)
        if evidence.completed_footer:
            if ready_run_seen and evidence.new_footer:
                ready_stamp = poll.reference
                ready_run_seen = False
                logger.info("ready completion confirmed by footer session=%s", pane.tmux_name)
        if (not run.active_turn and hook_end is not None
                and (hook_start is None or hook_end >= hook_start)
                and (ready_stamp is None or (hook_start is not None and hook_start > ready_stamp))):
            ready_stamp = hook_end
            ready_run_seen = False
        ready_completed_at = ready_stamp
    poll.pane_store.setdefault(pane.tmux_name, {}).update({
        "ready_run_seen": ready_run_seen,
        "ready_completed_at": ready_stamp.isoformat() if ready_stamp else "",
        "ready_footer_last": evidence.completed_footer or pane.previous.get("ready_footer_last", ""),
        "display_run_started_at": pane.previous.get("display_run_started_at", ""),
    })
    return ready_completed_at


def _run_clock(
    poll: _EntryPoll, reg: dict[str, Any], pane: _PaneSample, turn: _TurnView,
    evidence: _PhaseEvidence, wait: _WaitView, run: _RunRecord,
) -> tuple[datetime | None, _RunClock]:
    """Resolve the task start and the displayed, pausable run clock.

    Parameters: poll - shared poll inputs; reg - registry row; pane - pane sample; turn - effective turn;
        evidence - completion evidence; wait - phase after waits; run - recorded run.
    Returns: the task start, and the clock with its goal and capacity facts.
    """
    decision = wait.decision
    task_started_at = resolve_display_run_started_at(
        decision.phase,
        None if wait.limited else resolve_run_started_at(
            turn.agent if isinstance(turn.agent, dict) else None,
            active_turn=run.active_turn,
            working_since=run.working_since,
            allow_observed_codex=run.observed_codex_footer,
        ),
        poll.pane_store.setdefault(pane.tmux_name, {}),
        poll.reference,
    )
    native_goal_active, goal_started_at = (
        grok_thread_goal_clock(reg) if pane.kind == "grok" else codex_thread_goal_clock(
            reg, poll.reference, task_started_at, poll.session_starts.get(pane.tmux_name)
        )
    )
    # Vibe has no native goal store; a goal-mode launch sends the
    # objective as "Goal: ..." text, which is that session's active goal.
    vibe_goal_active = pane.kind == "vibe" and bool(vibe_goal_for_session(reg))
    display_started_at = (goal_started_at if native_goal_active and task_started_at is not None
                          and goal_started_at is not None else task_started_at)
    previous_clock = pane.previous.get("run_clock") or {}
    native_started_at = parse_iso_timestamp((turn.agent or {}).get("active_started_at"))
    previous_turn = parse_iso_timestamp(previous_clock.get("native_started_at"))
    model_at_capacity = decision.phase in {"RATE", PHASE_STOPPED} and (
        pane_model_at_capacity(pane.text) if pane.text.strip() else (
            pane.previous.get("model_at_capacity") is True
            and (previous_turn is None or native_started_at is None or previous_turn == native_started_at)
            and not evidence.hook_ended
        )
    )
    display_started_at, paused_elapsed, clock_state = resolve_paused_run_clock(
        display_started_at, now=poll.reference, running=run_phase_is_active(decision.phase),
        waiting=decision.phase in {PHASE_ATTN, "RATE"} or model_at_capacity,
        native_started_at=native_started_at, previous=previous_clock,
    )
    poll.pane_store[pane.tmux_name].update(run_clock=clock_state, model_at_capacity=model_at_capacity)
    clock = _RunClock(
        started_at=display_started_at, paused_elapsed=paused_elapsed, model_at_capacity=model_at_capacity,
        has_goal=(
            pane_has_active_goal(pane.text)
            or native_goal_active
            or (pane.kind == "opencode" and active_goal(
                reg, pane.text, run.active_turn or run_phase_is_active(decision.phase),
            ))
            or vibe_goal_active
        ),
    )
    return task_started_at, clock
