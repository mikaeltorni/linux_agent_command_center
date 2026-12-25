"""agent_status_publisher.py — the publish tick that refreshes entries and announces.
"""
from __future__ import annotations
import sys

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from scan_pass import scan_pass
from acc_cli_windows import remember_finished_cli_windows
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
from tracker_sessions import read_task_category, save_observed_reasoning_efforts
from agent_phase_resolve import (
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_INTERRUPTED,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_has_draft,
    live_text_box_present,
    pane_completed_footer,
    pane_has_active_goal,
    require_task_start,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    strip_live_text_box_draft,
)
from opencode_status import active_goal, native_turn, sync_terminal_clocks
from agent_work_history import (
    WorkHistory,
    load_work_history,
    resolve_last_worked_at,
    run_evidence_survives_startup,
)
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    pane_model_at_capacity,
    stale_pane_message,
)
from session_skills import attach_session_skills




def publish_agent_status_tick(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    state_dir: Path | None = None,
    apply_outlines: bool = True,
    outline_sync: KittyOutlineSync | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    work_history: WorkHistory | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    harness_rates: list[dict[str, object]] | None = None,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    persist_effort: bool = True,
    guard_tracker_write: bool = False,
) -> dict[str, Any]:
    """Publish lifecycle status and share live model selections across this tick.

    Parameters: state - tracker data; registry_rows - launch records; now - reference clock;
        capture_pane - pane reader; tmux_has_session - live probe; state_dir - tracker root;
        activity_state - pane observations; work_history - timing store; rate_limit_status - quota snapshot;
        apply_outlines - update window edges; outline_sync - outline driver; harness_rates - token rates;
        completion_text - final speech resolver; persist_effort - save observed effort;
        guard_tracker_write - defer speech claims during tracker writes.
    Returns: the published lifecycle snapshot.
    """
    print(
        f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} "
        f"capture_pane={capture_pane} tmux_has_session={tmux_has_session} state_dir={state_dir} "
        f"apply_outlines={apply_outlines} outline_sync={outline_sync} "
        f"activity_state={object.__repr__(activity_state)} work_history={work_history} "
        f"rate_limit_status={object.__repr__(rate_limit_status)} "
        f"harness_rates={object.__repr__(harness_rates)} completion_text={completion_text} "
        f"persist_effort={persist_effort} guard_tracker_write={guard_tracker_write}",
        file=sys.stderr,
    )
    with scan_pass():
        _result = _publish_agent_status_tick_impl(state, registry_rows, now=now, capture_pane=capture_pane, tmux_has_session=tmux_has_session, state_dir=state_dir, apply_outlines=apply_outlines, outline_sync=outline_sync, activity_state=activity_state, work_history=work_history, rate_limit_status=rate_limit_status, harness_rates=harness_rates, completion_text=completion_text, persist_effort=persist_effort, guard_tracker_write=guard_tracker_write)
    print(object.__repr__(_result), file=sys.stderr)
    return _result

def _with_observed_models(
    registry_rows: list[dict[str, Any]], entries: list[AgentStatusEntry],
) -> list[dict[str, Any]]:
    """Return registry rows carrying the model each live pane shows.

    Parameters: registry_rows - ACC session rows; entries - this poll's lifecycle rows.
    Returns: the same rows, copied only where a live model was observed.
    """
    live_models = {entry.tmux_name: entry.model for entry in entries if entry.model}
    if live_models:
        registry_rows = [
            {**row, "observed_model": live_models[row["tmux_name"]]}
            if row.get("tmux_name") in live_models else row
            for row in registry_rows
        ]
    return registry_rows


def _persist_observed_efforts(
    entries: list[AgentStatusEntry], registry_rows: list[dict[str, Any]], registered: dict[str, str],
    base: Path, reference: datetime,
) -> None:
    """Save reasoning efforts that differ from the registry.

    Parameters: entries - this poll's lifecycle rows; registry_rows - ACC session rows;
        registered - session IDs by tmux name; base - state directory; reference - poll clock.
    Returns: None.
    """
    previous_efforts = {
        row.get("tmux_name"): row.get("observed_reasoning_effort") for row in registry_rows
    }
    effort_changes = {
        (registered[entry.tmux_name], entry.tmux_name): entry.live_reasoning_effort
        for entry in entries
        if entry.live_reasoning_effort and registered.get(entry.tmux_name)
        and entry.live_reasoning_effort != previous_efforts.get(entry.tmux_name)
    }
    if effort_changes:
        save_observed_reasoning_efforts(effort_changes, base, reference.timestamp())


def _publish_agent_status_tick_impl(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    state_dir: Path | None = None,
    apply_outlines: bool = True,
    outline_sync: KittyOutlineSync | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    work_history: WorkHistory | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    harness_rates: list[dict[str, object]] | None = None,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    persist_effort: bool = True,
    guard_tracker_write: bool = False,
) -> dict[str, Any]:
    """Publish lifecycle status and share live model selections across this tick.

    Parameters: state - Mutable tracker state (``agents``).
        registry_rows: ACC session registry rows.
        now: Reference clock.
        capture_pane: Injectable pane capture.
        tmux_has_session: Injectable live probe.
        state_dir: Tracker directory for snapshots, durable readiness, and attention pulses.
        apply_outlines: When True, drive ACC-owned Kitty outlines.
        outline_sync: Injectable outline syncer for tests.
        activity_state: Injectable activity store for tests.
        work_history: Injectable work-history store for tests; the cached
            per-process store for this state directory is used otherwise.
        rate_limit_status: Optional poller document for tests. Runtime reads
            the same status file as the terminal's rate-limit banner.
        harness_rates: Latest background rate rows, avoiding a synchronous scan.
        completion_text: Optional resolver for final-agent speech when the end hook times out.
        persist_effort: Persist effort in a standalone tick. The continuous publisher
            delegates this to its independent effort poller.
        guard_tracker_write - defer speech claims while a tracker transaction is open.

    Returns: The snapshot document that was written. Persists changed live Codex effort
        and queues a completion sentence on a running-to-zero transition.
    """
    print(f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} capture_pane={capture_pane} tmux_has_session={tmux_has_session} state_dir={state_dir} apply_outlines={apply_outlines} outline_sync={outline_sync} activity_state={object.__repr__(activity_state)} work_history={work_history} rate_limit_status={object.__repr__(rate_limit_status)} harness_rates={harness_rates} completion_text={completion_text} persist_effort={persist_effort} guard_tracker_write={guard_tracker_write}")
    base = state_dir or default_state_dir()
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    pulses = load_attention_pulse_at(state_dir=base, now=reference)
    history = work_history if work_history is not None else load_work_history(
        state_dir=base
    )
    pane_store = _pane_activity if activity_state is None else activity_state
    registered = {
        str(row["tmux_name"]).strip(): str(row.get("id") or "")
        for row in registry_rows if row.get("tmux_name")
    }
    _restore_readiness(pane_store, registered, base)
    previous_questions = {name for name, pane in pane_store.items() if pane.get("awaiting_user_answer")}
    quota = read_rate_limit_status() if rate_limit_status is None else rate_limit_status
    entries = build_agent_status_entries(
        state,
        registry_rows,
        now=reference,
        capture_pane=capture_pane,
        tmux_has_session=tmux_has_session,
        attention_pulse_at=pulses,
        activity_state=activity_state,
        work_history=history,
        rate_limit_status=quota,
        state_dir=base,
    )
    # Handoffs, announcements and the taskbar read registry metadata. Give
    # them the same observation without changing the saved launch or resume.
    registry_rows = _with_observed_models(registry_rows, entries)
    if persist_effort:
        _persist_observed_efforts(entries, registry_rows, registered, base, reference)
    history.flush(now=reference)
    _failover_limited_sessions(entries, registry_rows, quota, reference, base, capture_pane, tmux_has_session)
    log_phase_transitions(entries)
    sync_terminal_clocks(entries)
    snapshot = build_status_snapshot(entries, now=reference)
    snapshot["codex_weekly_restricted"] = {
        str(instance): reset for instance, reset in
        codex_weekly_restrictions(quota, now=reference.timestamp(), state_dir=base).items()
    }
    attach_session_skills(snapshot, registry_rows, state_dir=base)
    try:
        attach_task_estimates(snapshot, registry_rows, state_dir=base, now=reference)
        for entry in entries:
            row = snapshot["by_tmux"].get(entry.tmux_name) or {}
            entry.task_time_estimate = row.get("task_time_estimate")
    except (OSError, sqlite3.Error, ValueError) as exc:
        logger.warning("task time estimates unavailable: %s", exc)
    _record_readiness(snapshot, registered, pane_store)
    quiet = {row.get("tmux_name") for row in registry_rows
             if str((row.get("launch_env") or {}).get("ATTS_SUPPRESS_ANNOUNCEMENTS") or "").lower()
             in {"1", "true", "yes", "y", "on", "shutdown", "poweroff"}}
    _annotate_rate_speech(snapshot, state, registry_rows, quiet, quota, reference, capture_pane)
    # Keep the separate rate watcher behind the combined announcement claim.
    if not announce_finished_transition(state, snapshot, base, completion_text, guard_tracker_write=guard_tracker_write):
        snapshot["completion_claim_deferred"] = True
    write_status_snapshot(snapshot, path=snapshot_path(base))
    announce_new_questions(registry_rows, previous_questions, quiet, pane_store, snapshot, base)
    publish_model_status_bar(entries, registry_rows, now=reference, state_dir=base,
                             harness_rates=harness_rates)
    if apply_outlines:
        apply_outlines_from_entries(
            entries, outline_sync=outline_sync, registry_rows=registry_rows, quota=quota,
        )
    try:
        remember_finished_cli_windows(entries, state_dir=base)
    except OSError as exc:
        logger.warning("finished CLI window record failed: %s", exc)
    print(object.__repr__(snapshot))
    return snapshot
