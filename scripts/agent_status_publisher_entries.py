"""agent_status_publisher.py — building agent status entries for running sessions.
"""
from __future__ import annotations
import sys

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
from antigravity_status import (
    ACTIVE as ANTIGRAVITY_WORKING, antigravity_footer_model, antigravity_question_picker, read_launch_status,
)
from tracker_sessions import read_task_category, save_observed_reasoning_efforts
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
    pane_awaits_background_agents,
    pane_completed_footer,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    require_task_start,
    strip_live_text_box_draft,
)
from opencode_status import active_goal, native_turn, session_wait, sync_terminal_clocks
from agent_run_start import (
    resolve_display_run_started_at, resolve_paused_run_clock, resolve_run_started_at,
    run_phase_is_active,
)
from agent_work_history import (
    WorkHistory,
    load_work_history,
    resolve_last_worked_at,
    run_evidence_survives_startup,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    uses_session_quota,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
    parse_iso_timestamp,
)
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_goal_for_session, vibe_session_effort
from agent_status_publisher_vibe import vibe_completion
from session_worktree import latest_worktree_for_kind, workflow_review_worktrees




def build_agent_status_entries(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    attention_pulse_at: dict[str, datetime] | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    work_history: WorkHistory | None = None,
    tmux_session_starts: Callable[[], dict[str, datetime]] | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> list[AgentStatusEntry]:
    """Derive lifecycle status using the selected model quota of each live terminal.

    Parameters: state - tracker data; registry_rows - launch records; now - reference clock;
        capture_pane - pane reader; tmux_has_session - live probe; state_dir - tracker root;
        activity_state - pane observations; work_history - timing store; rate_limit_status - quota snapshot;
        attention_pulse_at - notification times; idle_done_threshold_seconds - idle cutoff;
        inactive_done_seconds - shell grace period; tmux_session_starts - terminal start probe.
    Returns: lifecycle rows for live and linked sessions.
    """
    print(
        f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} "
        f"capture_pane={capture_pane} tmux_has_session={tmux_has_session} "
        f"attention_pulse_at={attention_pulse_at} activity_state={object.__repr__(activity_state)} "
        f"idle_done_threshold_seconds={idle_done_threshold_seconds} "
        f"inactive_done_seconds={inactive_done_seconds} work_history={work_history} "
        f"tmux_session_starts={tmux_session_starts} "
        f"rate_limit_status={object.__repr__(rate_limit_status)} state_dir={state_dir}",
        file=sys.stderr,
    )
    _result = _build_agent_status_entries_impl(state, registry_rows, now=now, capture_pane=capture_pane, tmux_has_session=tmux_has_session, attention_pulse_at=attention_pulse_at, activity_state=activity_state, idle_done_threshold_seconds=idle_done_threshold_seconds, inactive_done_seconds=inactive_done_seconds, work_history=work_history, tmux_session_starts=tmux_session_starts, rate_limit_status=rate_limit_status, state_dir=state_dir)
    print(object.__repr__(_result), file=sys.stderr)
    return _result

def _build_agent_status_entries_impl(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    attention_pulse_at: dict[str, datetime] | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    work_history: WorkHistory | None = None,
    tmux_session_starts: Callable[[], dict[str, datetime]] | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> list[AgentStatusEntry]:
    """Derive lifecycle status using the selected model quota of each live terminal.

    Parameters: state - Tracker ``state.json`` payload (``agents`` dict).
        registry_rows: ACC session registry rows.
        now: Reference clock.
        capture_pane: Injectable pane capture.
        tmux_has_session: Injectable live-session probe.
        attention_pulse_at: Optional note_id → pulse instant map.
        activity_state: Mutable pane activity store (tests).
        idle_done_threshold_seconds: Short idle threshold for RUNNING→DONE/DRAFT.
        inactive_done_seconds: Inactive-shell grace interval.
        work_history: Durable per-terminal work history, updated in place with
            this tick's observations. None keeps the tick history-free, which
            leaves ``last_worked_at`` unpublished (tests and one-shot callers).
        tmux_session_starts: Injectable probe for every live session's creation
            instant, called once per tick; defaults to the tmux probe.
        rate_limit_status: Poller document for account-specific blocks. None
            leaves one-shot direct builders independent of the live poller.
        state_dir - tracker state directory for native lifecycle samples.

    Returns: Live and tracked linked status rows with current capacity blocks and retained finishes.
    """
    print(f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} capture_pane={capture_pane} tmux_has_session={tmux_has_session} attention_pulse_at={attention_pulse_at} activity_state={object.__repr__(activity_state)} idle_done_threshold_seconds={idle_done_threshold_seconds} inactive_done_seconds={inactive_done_seconds} work_history={work_history} tmux_session_starts={tmux_session_starts} rate_limit_status={object.__repr__(rate_limit_status)} state_dir={state_dir}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    capture = capture_pane or capture_pane_tail
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        agents = {}
    from acc_model_status_bar import registered_codex_instance_ids

    registered_codex = registered_codex_instance_ids(state_dir) if state_dir else frozenset()
    provider_limits: dict[tuple[str, str], bool] = {}
    by_feature = _agents_by_feature_key(agents)
    live_names = list_live_acc_tmux_names(registry_rows, tmux_has_session=tmux_has_session)
    # One probe for every terminal's own start instant: the age of a restored
    # window must never predate the window (see agent_activity_age). Nothing
    # live means nothing to ask tmux about.
    session_starts = (
        (tmux_session_starts or list_acc_tmux_session_starts)() if live_names else {}
    )
    live_set = set(live_names)
    pulses = dict(attention_pulse_at or {})
    entries: list[AgentStatusEntry] = []
    seen_keys: set[str] = set()

    # Index registry by tmux for live terminals.
    registry_by_tmux: dict[str, dict[str, Any]] = {}
    for entry in registry_rows:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name:
            registry_by_tmux[tmux_name] = entry

    for tmux_name in live_names:
        reg = registry_by_tmux.get(tmux_name) or {}
        feature_key = _feature_key_for_registry_entry(reg)
        agent = by_feature.get(feature_key) if feature_key else None
        if agent is None:
            # Fall back: match agent by guessed tmux slug from token.
            for candidate in agents.values():
                if not isinstance(candidate, dict):
                    continue
                kind = str(candidate.get("kind") or "").strip()
                token = str(candidate.get("token") or "").strip()
                if not token or not kind:
                    continue
                slug = "".join(ch for ch in token if ch.isalnum())[:12] or "session"
                if tmux_name == f"acc-{kind}-{slug}":
                    agent = candidate
                    break
        note_id = ""
        if agent is not None:
            note_id = str(agent.get("phrase_automation_note_id") or "").strip()
        if not note_id:
            note_id = _note_id_from_registry(reg)
        kind = str((agent or {}).get("kind") or reg.get("kind") or "").strip()
        pane_sample = (capture_pane_tail(tmux_name, line_count=0)
                       if kind in {"vibe", "antigravity"} and capture_pane is None else capture(tmux_name))
        pane_text = pane_sample or ""
        reset_at = queued_reset_at(pane_text, now=reference) if kind in CODEX_TRANSCRIPT_KINDS else None
        pane_store = _pane_activity if activity_state is None else activity_state
        previous_pane = pane_store.get(tmux_name) or {}
        previous_footer_elapsed = previous_pane.get("footer_elapsed_seconds")
        footer_elapsed = codex_footer_elapsed_seconds(pane_text)
        footer_advancing = (
            isinstance(footer_elapsed, int)
            and isinstance(previous_footer_elapsed, int)
            and footer_elapsed > previous_footer_elapsed
        )
        footer_progress_at = (
            reference if footer_advancing else parse_iso_timestamp(previous_pane.get("footer_progress_at"))
        )
        pane_write_at = update_pane_activity(
            tmux_name,
            pane_text,
            now=reference,
            state=activity_state,
        )
        pane_store.setdefault(tmux_name, {}).update({
            "footer_elapsed_seconds": footer_elapsed,
            "footer_progress_at": footer_progress_at.isoformat() if footer_progress_at else "",
        })
        record = agent if isinstance(agent, dict) else reg
        # Phase resolution gets the *known* instant only: an unknown one used to
        # default to now, which read as "active right now" and flashed RUNNING
        # on every terminal the first time this process saw it.
        observed_activity = resolve_last_activity_at(
            record if isinstance(record, dict) else {},
            now=reference,
            tmux_last_write_at=pane_write_at,
            default_to_now=False,
        )
        last_activity = observed_activity or reference
        active_turn = bool(agent.get("active_turn")) if isinstance(agent, dict) else False
        native_state = None
        opencode_turn = native_turn(reg, reference) if kind == "opencode" else None
        if opencode_turn:
            start, end = opencode_turn
            active_turn = end is None
            agent = {**(agent or {}), "kind": kind, "active_turn": active_turn,
                     "active_started_at": start.isoformat(),
                     "active_completed_at": end.isoformat() if end else None}
        if kind == "antigravity" and agent:
            sample = read_launch_status(
                state_dir or default_state_dir(), str(agent.get("token") or ""), include_finish=True,
            )
            native_state = sample.get("state")
            started = parse_iso_timestamp(sample.get("started_at"))
            if started:
                agent = {**agent, "active_started_at": started.isoformat()}
            if native_state in ANTIGRAVITY_WORKING or native_state == "reviewing":
                active_turn = True
            elif native_state in {"idle", "error"}:
                active_turn = False
                completed = parse_iso_timestamp(sample.get("completed_at"))
                if completed and completed <= reference:
                    agent = {**agent, "active_completed_at": completed.isoformat()}
        pulse_at = pulses.get(note_id) if note_id else None
        decision = resolve_lifecycle_decision(
            alive=True,
            active_turn=active_turn,
            agent=agent if isinstance(agent, dict) else None,
            pane_text=pane_text,
            last_activity_at=observed_activity,
            pane_write_at=pane_write_at,
            now=reference,
            attention=pulse_at is not None,
            attention_pulse_at=pulse_at,
            idle_done_threshold_seconds=idle_done_threshold_seconds,
            inactive_done_seconds=inactive_done_seconds,
        )
        codex_instance = _codex_instance_from_registry(reg) or _codex_instance_from_agent(
            agent
        )
        if (
            kind == "codex"
            and active_turn
            and (decision.reason != "completed-footer" or (agent or {}).get("active_turn_id"))
            and decision.phase not in {PHASE_RUNNING, PHASE_STOPPED, PHASE_INTERRUPTED}
        ):
            # A native JSONL turn owns the run through task_complete/abort;
            # historical footers and redraws cannot end it. Without a bound
            # turn id, retain the final-footer fallback for missed Stop hooks.
            decision = LifecycleDecision(PHASE_RUNNING, "active-turn-hook")
        completed_footer = pane_completed_footer(pane_text)
        confirmed_completion = parse_iso_timestamp(previous_pane.get("ready_completed_at"))
        hook_start = parse_iso_timestamp((agent or {}).get("active_started_at"))
        completed_stale_hook = (
            confirmed_completion is not None and hook_start is not None
            and hook_start <= confirmed_completion
        )
        new_footer = bool(completed_footer) and completed_footer != previous_pane.get("ready_footer_last")
        if (
            (not active_turn or completed_stale_hook)
            and (
                (previous_pane.get("ready_run_seen") and new_footer)
                or previous_pane.get("ready_completed_at")
            )
            and (completed_footer or (confirmed_completion and reset_at is None))
            and decision.phase not in {PHASE_STOPPED, PHASE_INTERRUPTED, PHASE_DRAFT, PHASE_ATTN}
            and decision.reason != "in-flight-footer"
        ):
            # A proven finish survives a scrolled-away footer and idle redraws;
            # a fresh countdown, spinner, new hook, draft, or attention takes priority.
            decision = LifecycleDecision(PHASE_DONE, "completed-footer")
        hook_end = parse_iso_timestamp((agent or {}).get("active_completed_at"))
        hook_ended = (
            not active_turn and hook_end is not None
            and (hook_start is None or hook_end >= hook_start)
        )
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
            and not (kind == "claude" and pane_awaits_background_agents(pane_text))
        ):
            # A finished turn can leave its last spinner frame on screen. Claude's
            # Stop hook also fires while its background agents are still running.
            if live_text_box_has_draft(pane_text):
                decision = LifecycleDecision(PHASE_DRAFT, "completed-hook-with-draft")
            elif kind == "vibe" and hook_just_ended:
                decision = LifecycleDecision(PHASE_DONE, "completed-hook")
        if decision.phase not in {PHASE_INTERRUPTED, PHASE_STOPPED}:
            if opencode_turn and decision.phase in {PHASE_RUNNING, PHASE_DONE, PHASE_DRAFT}:
                if active_turn:
                    decision = LifecycleDecision(PHASE_RUNNING, "opencode-native-turn")
                elif decision.phase == PHASE_RUNNING:
                    decision = LifecycleDecision(PHASE_DONE, "opencode-native-end")
            if native_state in ANTIGRAVITY_WORKING:
                decision = LifecycleDecision(PHASE_RUNNING, "antigravity-native-turn")
            elif native_state in {"idle", "error"} and decision.phase == PHASE_RUNNING:
                decision = LifecycleDecision(PHASE_DONE, "antigravity-native-end")
        model = ""
        if kind == "antigravity":
            # A picker or redraw can temporarily hide the footer. Never carry
            # the prior selection into a different session reusing this name.
            identity = (reg.get("id"), session_starts.get(tmux_name))
            model = antigravity_footer_model(pane_text)
            if not model and previous_pane.get("antigravity_identity") == identity:
                model = previous_pane.get("antigravity_model", "")
            pane_store[tmux_name].update(antigravity_identity=identity, antigravity_model=model)
        quota_model = model or _session_model_for_quota(agent if isinstance(agent, dict) else None, reg)
        limit_timer = (
            timer_for_kind(
                kind,
                instance=codex_instance,
                status=rate_limit_status,
                now=reference.timestamp(),
                model=quota_model,
            )
            if rate_limit_status is not None
            and not uses_session_quota(kind, rate_limit_status)
            else None
        )
        pool = (kind, quota_model if kind == "antigravity" else "")
        if limit_timer is not None and pool not in provider_limits:
            provider_limits[pool] = provider_quota_exhausted(
                kind, rate_limit_status, reference.timestamp(),
                registered_codex=registered_codex, model=quota_model,
            )
        running_before_quota = running_for_handoff(decision, kind, active_turn)
        provider_exhausted = provider_limits.get(pool, False)
        ordinary = decision
        task_seen = bool(hook_start or hook_end or previous_pane.get("ready_run_seen")
                         or confirmed_completion or previous_pane.get("display_run_started_at"))
        decision, reset_at = resolve_provider_wait(
            decision, pane_text=pane_text, reset_at=reset_at,
            previous_pane=previous_pane, pane_state=pane_store.setdefault(tmux_name, {}),
            limit_timer=limit_timer, now=reference,
            native_turn_active=bool(active_turn and (agent or {}).get("active_turn_id")),
        )
        if kind == "opencode":
            decision, reset_at, provider_exhausted = session_wait(
                reg, decision, reference, provider_exhausted, reset_at,
            )
        limited = decision.phase == "RATE"
        decision = require_task_start(decision, kind=kind, active_turn=active_turn, task_seen=task_seen)
        # Keep the account event for speech, without displaying a countdown
        # on a pane that has no work waiting for that account.
        idle_phase = ""
        if decision.reason == "rate-limit-poller" and not provider_exhausted and not running_before_quota:
            idle_phase = require_task_start(
                ordinary, kind=kind, active_turn=active_turn, task_seen=task_seen,
            ).phase
            reset_at = None
            pane_store[tmux_name].pop("queued_reset_at", None)
        # A resumed native review clears even without a capture. A pane-only
        # question can stay open while native status keeps reporting working.
        awaiting_answer = pane_awaits_answer(
            kind, pane_text,
            bool(previous_pane.get("awaiting_user_answer") and not previous_pane.get("native_review")),
            native_state,
        )
        pane_store[tmux_name]["native_review"] = native_state == "reviewing"
        pane_store[tmux_name]["awaiting_user_answer"] = awaiting_answer
        native_input_wait = (kind == "opencode" and active_turn
                             and bool((agent or {}).get("opencode_input_requests")))
        if awaiting_answer or native_input_wait:
            decision = LifecycleDecision(PHASE_ATTN, AWAITING_USER_ANSWER)
            limited = False
            reset_at = None
            pane_store[tmux_name]["rate_wait_active"] = False
        run_token = ""
        if isinstance(agent, dict):
            run_token = str(agent.get("token") or agent.get("queue_id") or "").strip()
            kind = str(agent.get("kind") or kind).strip()
        if not run_token:
            run_token = str(reg.get("id") or tmux_name).strip()
        key = run_token or tmux_name
        seen_keys.add(key)
        # Fold this terminal's work state into the durable history *before*
        # building the row: the record it returns is what tells a restored
        # terminal when its agent last worked, which no live record survives a
        # reboot to answer.
        turn_started_at = (agent or {}).get("active_started_at")
        turn_ended_at = (agent or {}).get("active_completed_at")
        if kind == "vibe" and active_turn and decision.phase == PHASE_DONE:
            finish = confirmed_completion if completed_stale_hook else vibe_completion(
                reg, agent.get("active_turn_id") or "", hook_start, reference,
            )
            if finish is not None:
                active_turn = False
                turn_ended_at = finish.isoformat()
        last_worked_at: datetime | None = None
        working_since: datetime | None = None
        observed_codex_footer = False
        correct_observed_start = False
        if work_history is not None:
            # A session restore repaints its resumed transcript into the fresh
            # pane, which reads as a pane change and therefore as RUNNING. That
            # is not work: trust only positive run evidence until the terminal
            # has settled, or every restored window claims it worked just now.
            if kind == "codex":
                # After a confirmed start, a missing timestamp can be recovered
                # from the footer clock advancing across two
                # samples; then hold that proof briefly across redraw gaps.
                prior_start = work_history.get(tmux_name).working_since
                recorded_start = parse_iso_timestamp(turn_started_at) if active_turn else None
                inferred_start = (
                    reference - timedelta(seconds=footer_elapsed)
                    if decision.reason == "in-flight-footer"
                    and footer_advancing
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
                    footer_progress_at is not None
                    and (reference - footer_progress_at).total_seconds()
                    <= CODEX_FOOTER_PROGRESS_HOLD_SECONDS
                )
                observed_codex_footer = (
                    decision.reason == "in-flight-footer"
                    and isinstance(footer_elapsed, int)
                    and isinstance(previous_footer_elapsed, int)
                    and footer_elapsed >= previous_footer_elapsed
                    and recent_progress
                    and candidate_start is not None
                    and (
                        completed_at is None
                        or candidate_start > completed_at
                        or (
                            footer_progress_at is not None
                            and footer_progress_at > completed_at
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
                            tmux_name,
                        )
            else:
                observed_working = run_phase_is_active(
                    decision.phase
                ) and run_evidence_survives_startup(
                    decision.reason,
                    active_turn=active_turn,
                    session_started_at=session_starts.get(tmux_name),
                    now=reference,
                )
            if limited or decision.reason == "completed-footer":
                # A missed Stop hook must not keep advancing the completion
                # identity and rearm every consumer's ready cue on each poll.
                observed_working = False
            work_record = work_history.observe(
                tmux_name,
                working=observed_working,
                turn_started_at=turn_started_at,
                turn_ended_at=turn_ended_at,
                correct_observed_start=correct_observed_start,
                now=reference,
            )
            working_since = work_record.working_since
            last_worked_at = resolve_last_worked_at(
                work_record,
                turn_started_at=turn_started_at if active_turn else None,
                turn_ended_at=turn_ended_at,
            )
        # A quiet prompt can briefly look DONE during launch or redraw. Only
        # an actual end hook or final footer after a proven run earns a glow.
        ready_run_seen = bool(previous_pane.get("ready_run_seen"))
        ready_stamp = parse_iso_timestamp(previous_pane.get("ready_completed_at"))
        # Claude rows record no turn start, so its live spinner proves the run.
        run_proven = observed_codex_footer or (
            kind == "claude" and decision.reason == "in-flight-footer"
        ) or (
            active_turn and decision.phase == PHASE_RUNNING
            and parse_iso_timestamp(turn_started_at) is not None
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
            hook_end = parse_iso_timestamp(turn_ended_at)
            hook_start = parse_iso_timestamp(turn_started_at)
            if completed_footer:
                if ready_run_seen and new_footer:
                    ready_stamp = reference
                    ready_run_seen = False
                    logger.info("ready completion confirmed by footer session=%s", tmux_name)
            if (not active_turn and hook_end is not None
                    and (hook_start is None or hook_end >= hook_start)
                    and (ready_stamp is None or (hook_start is not None and hook_start > ready_stamp))):
                ready_stamp = hook_end
                ready_run_seen = False
            ready_completed_at = ready_stamp
        pane_store.setdefault(tmux_name, {}).update({
            "ready_run_seen": ready_run_seen,
            "ready_completed_at": ready_stamp.isoformat() if ready_stamp else "",
            "ready_footer_last": completed_footer or previous_pane.get("ready_footer_last", ""),
            "display_run_started_at": previous_pane.get("display_run_started_at", ""),
        })
        task_started_at = resolve_display_run_started_at(
            decision.phase,
            None if limited else resolve_run_started_at(
                agent if isinstance(agent, dict) else None,
                active_turn=active_turn,
                working_since=working_since,
                allow_observed_codex=observed_codex_footer,
            ),
            pane_store.setdefault(tmux_name, {}),
            reference,
        )
        native_goal_active, goal_started_at = (
            grok_thread_goal_clock(reg) if kind == "grok" else codex_thread_goal_clock(
                reg, reference, task_started_at, session_starts.get(tmux_name)
            )
        )
        # Vibe has no native goal store; a goal-mode launch sends the
        # objective as "Goal: ..." text, which is that session's active goal.
        vibe_goal_active = kind == "vibe" and bool(vibe_goal_for_session(reg))
        display_started_at = (goal_started_at if native_goal_active and task_started_at is not None
                              and goal_started_at is not None else task_started_at)
        previous_clock = previous_pane.get("run_clock") or {}
        native_started_at = parse_iso_timestamp((agent or {}).get("active_started_at"))
        previous_turn = parse_iso_timestamp(previous_clock.get("native_started_at"))
        model_at_capacity = decision.phase in {"RATE", PHASE_STOPPED} and (
            pane_model_at_capacity(pane_text) if pane_text.strip() else (
                previous_pane.get("model_at_capacity") is True
                and (previous_turn is None or native_started_at is None or previous_turn == native_started_at)
                and not hook_ended
            )
        )
        display_started_at, paused_elapsed, clock_state = resolve_paused_run_clock(
            display_started_at, now=reference, running=run_phase_is_active(decision.phase),
            waiting=decision.phase in {PHASE_ATTN, "RATE"} or model_at_capacity,
            native_started_at=native_started_at, previous=previous_clock,
        )
        pane_store[tmux_name].update(run_clock=clock_state, model_at_capacity=model_at_capacity)
        live_effort = codex_footer_reasoning_effort(pane_text) if kind in CODEX_TRANSCRIPT_KINDS else ""
        if not live_effort and kind == "vibe":
            live_effort = vibe_session_effort(reg)
        _, launch_effort = task_time_dimensions(reg)
        review_worktrees = workflow_review_worktrees(reg)
        entries.append(
            AgentStatusEntry(
                key=key,
                category=read_task_category(
                    state_dir or default_state_dir(), str(reg.get("project_path") or ""), feature_key
                ),
                reasoning_effort=live_effort or str(reg.get("observed_reasoning_effort") or launch_effort),
                live_reasoning_effort=live_effort,
                model=model,
                phase=decision.phase,
                last_activity_at=last_activity,
                run_token=run_token,
                kind=kind,
                tmux_name=tmux_name,
                note_id=note_id,
                active_turn=active_turn,
                phase_reason=decision.reason,
                codex_instance=codex_instance,
                project_path=_project_path_for(reg, agent),
                worktree_path=review_worktrees[0] if review_worktrees else _worktree_path_for(reg, agent),
                review_worktrees=review_worktrees,
                run_started_at=display_started_at,
                paused_elapsed_seconds=paused_elapsed,
                task_started_at=task_started_at,
                last_worked_at=last_worked_at,
                ready_completed_at=ready_completed_at,
                session_started_at=session_starts.get(tmux_name),
                goal_active=(
                    pane_has_active_goal(pane_text)
                    or native_goal_active
                    or (kind == "opencode" and active_goal(
                        reg, pane_text, active_turn or run_phase_is_active(decision.phase),
                    ))
                    or vibe_goal_active
                ),
                queued_reset_at=reset_at,
                model_at_capacity=model_at_capacity,
                running_before_quota=running_before_quota,
                provider_exhausted=provider_exhausted,
                idle_phase=idle_phase,
            )
        )

    # Linked agents whose tmux is gone still publish DONE so badges survive restarts.
    for agent in agents.values():
        if not isinstance(agent, dict):
            continue
        token = str(agent.get("token") or agent.get("queue_id") or "").strip()
        if not token or token in seen_keys:
            continue
        note_id = str(agent.get("phrase_automation_note_id") or "").strip()
        if not note_id and not bool(agent.get("active_turn")):
            # Unlinked finished agents without note id are not consumer-facing.
            continue
        last_activity = resolve_last_activity_at(agent, now=reference)
        decision = resolve_lifecycle_decision(
            alive=False,
            active_turn=False,
            agent=agent,
            last_activity_at=last_activity,
            now=reference,
        )
        entries.append(
            AgentStatusEntry(
                key=token,
                phase=decision.phase,
                last_activity_at=last_activity,
                run_token=token,
                kind=str(agent.get("kind") or "").strip(),
                tmux_name="",
                note_id=note_id,
                active_turn=False,
                phase_reason=decision.reason,
                codex_instance=_codex_instance_from_agent(agent),
                project_path=_project_path_for({}, agent),
                worktree_path=_worktree_path_for({}, agent),
            )
        )
        seen_keys.add(token)

    print(entries)
    return entries


def log_phase_transitions(
    entries: list[AgentStatusEntry],
    *,
    state: dict[str, tuple[str, str]] | None = None,
) -> list[tuple[str, str, str]]:
    """Log initial phases and real transitions; return transitions for tests.

    Stable polls stay silent. A reason-only change is retained for the next
    transition and emitted at DEBUG, while a color-changing phase transition is
    emitted at INFO with its winning evidence.
    """
    store = _published_phases if state is None else state
    seen: set[str] = set()
    transitions: list[tuple[str, str, str]] = []
    for entry in entries:
        key = (entry.key or entry.tmux_name).strip()
        if not key:
            continue
        seen.add(key)
        current = (entry.phase, entry.phase_reason)
        previous = store.get(key)
        store[key] = current
        if previous is None:
            logger.info(
                "agent phase observed key=%s tmux=%s kind=%s phase=%s reason=%s",
                key,
                entry.tmux_name,
                entry.kind,
                entry.phase,
                entry.phase_reason,
            )
            continue
        if previous[0] != entry.phase:
            transitions.append((key, previous[0], entry.phase))
            logger.info(
                "agent phase transition key=%s tmux=%s kind=%s from=%s to=%s reason=%s",
                key,
                entry.tmux_name,
                entry.kind,
                previous[0],
                entry.phase,
                entry.phase_reason,
            )
        elif previous[1] != entry.phase_reason:
            logger.debug(
                "agent phase evidence changed key=%s tmux=%s phase=%s from=%s to=%s",
                key,
                entry.tmux_name,
                entry.phase,
                previous[1],
                entry.phase_reason,
            )
    for stale_key in set(store) - seen:
        store.pop(stale_key, None)
    return transitions
