"""agent_status_publisher.py — background publisher loop and harness rate refresh.
"""
from __future__ import annotations

import sys
import threading
import time
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from acc_logging_utils import report_failure
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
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
    pane_completed_footer,
    resolve_last_activity_at,
    require_task_start,
    strip_live_text_box_draft,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
)
from acc_daily_runtime import RuntimeLedger
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_goal_for_session, vibe_session_effort




# Longest time a blocked first status tick may hold back the other workers.
STARTUP_GRACE_SECONDS = 15.0


# Pause before replacing a token-rate worker that ended unexpectedly.
RATE_RETRY_SECONDS = 5.0


# Target time between the starts of two status passes, and the longest rest.
PUBLISH_INTERVAL_SECONDS = 0.2
MAX_PUBLISH_REST_SECONDS = 1.0


def _active_agent_weight(row: Mapping[str, Any]) -> int:
    """Count one running session plus any active subagents reported on it.

    Parameters: row - published status or model-bar agent row.
    Returns: positive agent weight (1 plus valid positive integer active_subagents).
    """
    print(f"row={object.__repr__(row)}")
    subagents = row.get("active_subagents")
    extra = subagents if type(subagents) is int and subagents > 0 else 0
    result = 1 + extra
    print(result)
    return result


def active_counts_from_snapshot(snapshot: Mapping[str, Any] | None) -> dict[str, int]:
    """Count actively running agents and their active subagents by harness.

    Parameters: snapshot - published agent_status_snapshot document or None.
    Returns: mapping of harness kind to concurrent running agent count.
    """
    print(f"snapshot={object.__repr__(snapshot)}")
    result: dict[str, int] = {}
    if isinstance(snapshot, Mapping):
        for entry in snapshot.get("entries") or ():
            if not isinstance(entry, Mapping) or not entry.get("run_active"):
                continue
            kind = entry.get("kind")
            if not isinstance(kind, str) or not kind:
                continue
            result[kind] = result.get(kind, 0) + _active_agent_weight(entry)
    print(result)
    return result


def active_models_from_bar(payload: Mapping[str, Any] | None) -> dict[tuple[str, str, str], int]:
    """Count actively running agents and their active subagents by (model, kind, effort).

    Parameters: payload - published model_status_bar document or None.
    Returns: mapping of (model_name, kind, effort) tuples to running agent counts.
    """
    print(f"payload={object.__repr__(payload)}")
    result: dict[tuple[str, str, str], int] = {}
    if isinstance(payload, Mapping):
        for provider in payload.get("providers") or ():
            if not isinstance(provider, Mapping):
                continue
            provider_kind = str(provider.get("kind") or "").strip().lower()
            for agent in provider.get("agents") or ():
                if not isinstance(agent, Mapping) or not agent.get("run_active"):
                    continue
                model_name = str(agent.get("model") or "").strip()
                kind = str(agent.get("kind") or provider_kind).strip().lower()
                if not model_name or model_name.lower() == kind:
                    continue
                effort = str(agent.get("reasoning_effort") or "").strip().lower()
                key = (model_name, kind, effort)
                result[key] = result.get(key, 0) + _active_agent_weight(agent)
    print(result)
    return result


def publish_rest_seconds(elapsed: float) -> float:
    """Return how long to rest after a status pass.

    A pass slower than half the interval rests as long as it took, so the
    publisher never uses more than about half a CPU core.
    Parameters: elapsed - seconds the pass took.
    Returns: seconds to wait before the next pass.
    """
    print(f"elapsed={elapsed}", file=sys.stderr)
    result = max(PUBLISH_INTERVAL_SECONDS - elapsed, min(elapsed, MAX_PUBLISH_REST_SECONDS))
    print(result, file=sys.stderr)
    return result


def _refresh_harness_rates(stop: threading.Event, rate_state: dict[str, Any]) -> None:
    """Keep a token-rate worker process running beside lifecycle publication.

    Parameters: stop - monitor shutdown event; rate_state - atomic latest rate rows.
    Returns: None.
    """
    print(f"stop={stop} rate_state={rate_state}")
    import harness_rate_worker

    while not stop.is_set():
        try:
            harness_rate_worker.relay_rates(stop, rate_state)
        except Exception as exc:
            print(f"harness rate collection unavailable: {exc}")
        stop.wait(RATE_RETRY_SECONDS)
    print(None)


def _poll_live_reasoning_efforts(registry: list[dict[str, Any]], root: Path, observed_at: float) -> None:
    """Capture only the visible Codex-family panes and save changed selections.

    Parameters: registry - current rows; root - tracker state directory;
        observed_at - epoch when this round of pane capture started.
    Returns: None.
    """
    print(f"registry={object.__repr__(registry)} root={root} observed_at={observed_at}")
    rows_by_name = {
        row["tmux_name"]: row for row in registry
        if row.get("kind") in CODEX_TRANSCRIPT_KINDS and row.get("tmux_name") and row.get("id")
    }
    changes = {}
    for name in list_live_acc_tmux_names(list(rows_by_name.values())):
        row = rows_by_name[name]
        effort = codex_footer_reasoning_effort(capture_pane_tail(name, line_count=0) or "")
        if effort and effort != row.get("observed_reasoning_effort"):
            changes[(row["id"], name)] = effort
    if changes:
        save_observed_reasoning_efforts(changes, root, observed_at)
    print(None)


@contextmanager
def background_status_publisher(
    read_state: Callable[[], dict[str, Any]],
    read_registry: Callable[[], list[dict[str, Any]]],
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    startup_grace: float = STARTUP_GRACE_SECONDS,
):
    """Publish lifecycle status and sample live effort on independent workers.

    Thin wrapper delegating to _background_status_publisher_impl.
    Parameters: read_state, read_registry, completion_text; startup_grace - longest wait for the first tick.
    Returns: the _background_status_publisher_impl result.
    """
    print(f"read_state={read_state}, read_registry={read_registry}, completion_text={completion_text}, startup_grace={startup_grace}", file=sys.stderr)
    _gen_result = yield from _background_status_publisher_impl(read_state, read_registry, completion_text, startup_grace)
    print(_gen_result, file=sys.stderr)
    return _gen_result

def _background_status_publisher_impl(
    read_state: Callable[[], dict[str, Any]],
    read_registry: Callable[[], list[dict[str, Any]]],
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    startup_grace: float = STARTUP_GRACE_SECONDS,
):
    """Publish lifecycle status and sample live effort on independent workers.

    The first tick runs alone: every other worker, and the caller, starts once
    it finishes, because they would otherwise compete with it for one
    interpreter lock and leave the taskbar empty for many seconds after login.

    Parameters: read_state - read an atomically saved tracker snapshot without acquiring
            the scanner's long-held write lock. The worker never saves it.
        read_registry: Read the current session registry, including new panes.
        completion_text: Optional final-agent speech resolver for a missing end hook.
        startup_grace: Longest seconds to hold other work for a blocked first tick.

    Returns: Context yielding the sole status-publishing thread owned by this monitor. The caller
        must not also publish ticks while it is alive. Shutdown wakes its wait
        immediately; a blocked external probe cannot prevent process exit.
    """
    print(f"read_state={read_state} read_registry={read_registry} completion_text={completion_text} startup_grace={startup_grace}")
    stop = threading.Event()
    first_tick = threading.Event()
    question_wake = threading.Event()
    rate_state: dict[str, Any] = {"rows": []}

    def observe_starts() -> None:
        """Refresh workflow UI directly from native starts while slow ticks run.

        Parameters: none.
        Returns: None.
        """
        print('parameters=none')
        from agent_workflow_status import NativeWorkflowStarts
        observer = NativeWorkflowStarts(default_state_dir())
        refresh_at = 0.0
        while not stop.is_set():
            try:
                instant = time.perf_counter()
                if instant >= refresh_at:
                    observer.refresh(read_state(), read_registry())
                    refresh_at = instant + 1.0
                observer.poll()
            except (OSError, ValueError, TypeError):
                pass  # best-effort UI observation never mutates lifecycle state
            stop.wait(0.05)
        print(None)

    def observe_efforts() -> None:
        """Save Codex effort every two seconds independently of dashboard work.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        print("ACC reasoning effort polling started (2-second interval)", file=sys.stderr)
        root = default_state_dir()
        while not stop.is_set():
            started = time.monotonic()
            observed_at = time.time()
            try:
                _poll_live_reasoning_efforts(read_registry(), root, observed_at)
            except (OSError, TypeError, ValueError) as exc:
                report_failure(f"ACC reasoning effort poll failed: {exc}")
            stop.wait(max(0.02, 2.0 - (time.monotonic() - started)))
        print(None)

    def run() -> None:
        """Keep lifecycle polling independent of slow optional collectors.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        ledger = RuntimeLedger(default_state_dir())
        logger.info("background status publisher started interval=0.2s")
        while not stop.is_set():
            started = time.monotonic()
            try:
                global _last_model_status_payload
                _last_model_status_payload = None
                reference = datetime.now(timezone.utc)
                snapshot = publish_agent_status_tick(
                    read_state(), read_registry(), now=reference,
                    harness_rates=rate_state["rows"], completion_text=completion_text,
                    persist_effort=False, guard_tracker_write=True,
                )
                active_counts = active_counts_from_snapshot(snapshot)
                active_models = active_models_from_bar(_last_model_status_payload)
                ledger.observe(reference.timestamp(), active_counts, active_models)
            except Exception as exc:  # best-effort display boundary
                logger.warning("background status publish failed: %s", exc)
            first_tick.set()
            question_wake.wait(publish_rest_seconds(time.monotonic() - started))
            question_wake.clear()
        logger.info("background status publisher stopped")
        print(None)

    def calibrate() -> None:
        """Scan completed local transcripts outside the responsive status worker."""
        history = TaskTimeHistory(default_state_dir(), timeout=5.0)
        while not stop.is_set():
            try:
                imported = history.backfill(read_registry(), stop=stop.is_set)
                if imported:
                    logger.info("task time history imported samples=%d", imported)
            except Exception as exc:
                logger.warning("task time calibration unavailable: %s", exc)
            stop.wait(60.0)

    calibration = threading.Thread(target=calibrate, name="acc-task-time-calibration", daemon=True)
    rates_worker = threading.Thread(target=_refresh_harness_rates, args=(stop, rate_state),
                                    name="acc-harness-rate-collector", daemon=True)
    worker = threading.Thread(target=run, name="acc-status-publisher", daemon=True)
    starts_worker = threading.Thread(target=observe_starts, name="acc-workflow-starts", daemon=True)
    effort_worker = threading.Thread(target=observe_efforts, name="acc-reasoning-effort", daemon=True)
    question_worker = threading.Thread(target=watch_taskbar_questions, args=(stop, question_wake),
                                       name="acc-taskbar-questions", daemon=True)
    optional_workers = (question_worker, starts_worker, effort_worker, calibration, rates_worker)
    started_workers = []
    worker.start()
    try:
        if not first_tick.wait(startup_grace):
            logger.warning("first status tick still running after %.1fs; starting other workers", startup_grace)
        for optional in optional_workers:
            optional.start()
            started_workers.append(optional)
        yield worker
    finally:
        stop.set()
        question_wake.set()
        worker.join(timeout=2.0)
        for optional in started_workers:
            optional.join(timeout=0.2)
    print(None)
