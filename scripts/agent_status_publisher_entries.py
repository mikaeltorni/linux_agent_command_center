"""agent_status_publisher.py — building agent status entries for running sessions.
"""
from __future__ import annotations
import sys

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
from tracker_sessions import read_task_category, save_observed_reasoning_efforts
from agent_phase_resolve import (
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_reasoning_effort,
    live_text_box_has_draft,
    live_text_box_present,
    resolve_last_activity_at,
    strip_live_text_box_draft,
)
from opencode_status import sync_terminal_clocks
from agent_work_history import WorkHistory, load_work_history
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
)
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_session_effort
from session_worktree import latest_worktree_for_kind, workflow_review_worktrees, workflow_worktree_features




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


def _terminal_entry(poll: _EntryPoll, reg: dict[str, Any], tmux_name: str) -> AgentStatusEntry:
    """Build one live terminal's status row and update its stored pane facts.

    Parameters: poll - shared poll inputs; reg - terminal's registry row; tmux_name - live session.
    Returns: the terminal's published lifecycle row.
    """
    print(f"poll={object.__repr__(poll)} reg=<private session> tmux_name={tmux_name}", file=sys.stderr)
    feature_key = _feature_key_for_registry_entry(reg)
    agent = _terminal_agent(poll, reg, tmux_name)
    note_id = ""
    if agent is not None:
        note_id = str(agent.get("phrase_automation_note_id") or "").strip()
    if not note_id:
        note_id = _note_id_from_registry(reg)
    kind = str((agent or {}).get("kind") or reg.get("kind") or "").strip()
    pane = _sample_pane(poll, tmux_name, kind)
    if kind in CODEX_TRANSCRIPT_KINDS:
        reset_at = queued_reset_at(pane.text, now=poll.reference)
    elif kind == "claude":
        reset_at = claude_queued_reset_at(
            pane.text,
            now=poll.reference,
            fallback_zone=str(pane.previous.get("claude_reset_zone") or ""),
            pane_state=poll.pane_store.setdefault(pane.tmux_name, {}),
        )
    else:
        reset_at = None
    turn = _terminal_turn(poll, reg, agent, pane)
    phase_reset = reset_at or retained_scrolled_reset(
        pane.text, previous_pane=pane.previous, now=poll.reference,
    )
    evidence = _terminal_phase(poll, pane, turn, note_id, phase_reset)
    codex_instance = _codex_instance_from_registry(reg) or _codex_instance_from_agent(turn.agent)
    model = _terminal_model(poll, reg, pane)
    wait = _quota_wait(poll, reg, pane, turn, evidence, model, codex_instance, reset_at)
    wait = _user_input_wait(poll, pane, turn, wait)
    run = _record_run(poll, reg, pane, turn, evidence, wait)
    ready_completed_at = _ready_cue(poll, pane, evidence, wait.decision, run)
    task_started_at, clock = _run_clock(poll, reg, pane, turn, evidence, wait, run)
    run_token = ""
    if isinstance(turn.agent, dict):
        run_token = str(turn.agent.get("token") or turn.agent.get("queue_id") or "").strip()
    if not run_token:
        run_token = str(reg.get("id") or pane.tmux_name).strip()
    key = run_token or pane.tmux_name
    live_effort = codex_footer_reasoning_effort(pane.text) if pane.kind in CODEX_TRANSCRIPT_KINDS else ""
    if not live_effort and pane.kind == "vibe":
        live_effort = vibe_session_effort(reg)
    _, launch_effort = task_time_dimensions(reg)
    review_worktrees = workflow_review_worktrees(reg)
    entry = AgentStatusEntry(
        key=key,
        category=read_task_category(
            poll.state_dir or default_state_dir(), str(reg.get("project_path") or ""), feature_key
        ),
        reasoning_effort=live_effort or str(reg.get("observed_reasoning_effort") or launch_effort),
        live_reasoning_effort=live_effort,
        model=model,
        phase=wait.decision.phase,
        last_activity_at=turn.last_activity,
        run_token=run_token,
        kind=pane.kind,
        tmux_name=pane.tmux_name,
        note_id=note_id,
        active_turn=run.active_turn,
        phase_reason=wait.decision.reason,
        codex_instance=codex_instance,
        project_path=_project_path_for(reg, turn.agent),
        worktree_path=review_worktrees[0] if review_worktrees else _worktree_path_for(reg, turn.agent),
        review_worktrees=review_worktrees,
        review_worktree_features=workflow_worktree_features(reg, review_worktrees),
        run_started_at=clock.started_at,
        paused_elapsed_seconds=clock.paused_elapsed,
        task_started_at=task_started_at,
        last_worked_at=run.last_worked_at,
        ready_completed_at=ready_completed_at,
        session_started_at=poll.session_starts.get(pane.tmux_name),
        goal_active=clock.has_goal,
        queued_reset_at=wait.reset_at,
        model_at_capacity=clock.model_at_capacity,
        running_before_quota=wait.running_before_quota,
        provider_exhausted=wait.provider_exhausted,
        idle_phase=wait.idle_phase,
        has_draft=wait.decision.phase == PHASE_DRAFT or live_text_box_has_draft(pane.text),
    )
    print(object.__repr__(entry), file=sys.stderr)
    return entry


def _unlinked_finished_entries(
    agents: dict[str, Any], seen_keys: set[str], reference: datetime,
) -> list[AgentStatusEntry]:
    """Keep publishing linked agents whose terminal is gone, so badges survive restarts.

    Parameters: agents - tracker records; seen_keys - keys already published; reference - poll clock.
    Returns: one row per remaining linked or active agent.
    """
    entries: list[AgentStatusEntry] = []
    seen_keys = set(seen_keys)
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
        decision = LifecycleDecision(PHASE_DONE, "session-dead")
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
    return entries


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
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        agents = {}
    from acc_model_status_bar import registered_codex_instance_ids

    registered_codex = registered_codex_instance_ids(state_dir) if state_dir else frozenset()
    by_feature = _agents_by_feature_key(agents)
    live_names = list_live_acc_tmux_names(registry_rows, tmux_has_session=tmux_has_session)
    # One probe for every terminal's own start instant: the age of a restored
    # window must never predate the window (see agent_activity_age). Nothing
    # live means nothing to ask tmux about.
    session_starts = (
        (tmux_session_starts or list_acc_tmux_session_starts)() if live_names else {}
    )
    pulses = dict(attention_pulse_at or {})
    poll = _EntryPoll(
        reference=reference, agents=agents, by_feature=by_feature, capture_pane=capture_pane,
        pane_store=_pane_activity if activity_state is None else activity_state, pulses=pulses,
        session_starts=session_starts, idle_done_seconds=idle_done_threshold_seconds,
        inactive_done_seconds=inactive_done_seconds, work_history=work_history,
        rate_limit_status=rate_limit_status, registered_codex=registered_codex,
        provider_limits={}, state_dir=state_dir,
    )

    # Index registry by tmux for live terminals.
    registry_by_tmux: dict[str, dict[str, Any]] = {}
    for entry in registry_rows:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name:
            registry_by_tmux[tmux_name] = entry
    if capture_pane is None and live_names:
        # One tmux command for all terminals instead of a process for each.
        history = {}
        for name in live_names:
            reg = registry_by_tmux.get(name) or {}
            kind = str((_terminal_agent(poll, reg, name) or {}).get("kind") or reg.get("kind") or "").strip()
            history[name] = pane_history(kind)
        poll.captured.update(capture_visible_panes(live_names, history))
    entries = [
        _terminal_entry(poll, registry_by_tmux.get(tmux_name) or {}, tmux_name) for tmux_name in live_names
    ]
    entries += _unlinked_finished_entries(agents, {entry.key for entry in entries}, reference)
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
