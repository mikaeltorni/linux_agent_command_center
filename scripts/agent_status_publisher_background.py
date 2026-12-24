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
    resolve_lifecycle_decision,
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
        rows: list[dict[str, Any]] = []
        questions: dict[str, bool] = {}
        while not stop.is_set():
            started = time.monotonic()
            try:
                reference = datetime.now(timezone.utc)
                snapshot = publish_agent_status_tick(
                    read_state(), read_registry(), now=reference,
                    harness_rates=rate_state["rows"], completion_text=completion_text,
                    persist_effort=False, guard_tracker_write=True,
                )
                active_counts: dict[str, int] = {}
                rows = snapshot["entries"]
                for entry in rows:
                    if entry["run_active"]:
                        kind = entry["kind"]
                        active_counts[kind] = active_counts.get(kind, 0) + 1
                ledger.observe(reference.timestamp(), active_counts)
            except Exception as exc:  # best-effort display boundary
                logger.warning("background status publish failed: %s", exc)
            first_tick.set()
            rest_until_question_change(
                stop, publish_rest_seconds(time.monotonic() - started), rows, questions,
            )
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

    def refresh_opencode_free() -> None:
        """Republish the local OpenCode free-tier reading for the taskbar poller.

        The agentic-cli-status poller embeds ``opencode_free.json`` as
        ``clis.opencode_free``; recomputing it from the local opencode.db here
        keeps the bar current without any network use or quota consumption.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        while not stop.is_set():
            try:
                import opencode_free_usage
                opencode_free_usage.publish_reading(opencode_free_usage.compute_reading())
            except Exception as exc:  # best-effort display boundary
                print(f"opencode free usage publish failed: {exc}")
            stop.wait(15.0)
        print(None)

    calibration = threading.Thread(target=calibrate, name="acc-task-time-calibration", daemon=True)
    rates_worker = threading.Thread(target=_refresh_harness_rates, args=(stop, rate_state),
                                    name="acc-harness-rate-collector", daemon=True)
    free_worker = threading.Thread(target=refresh_opencode_free,
                                   name="acc-opencode-free-usage", daemon=True)

    def run_opencode_free_continue() -> None:
        """Auto-continue opencode panes once the free-tier daily reset passes.

        OpenCode has no native auto-continue for the free limit (unlike
        Codex's "Resuming in …"), so this watcher dismisses the free-limit
        dialog and re-sends the session's last prompt after the reset.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        import opencode_free_continue
        while not stop.is_set():
            try:
                if opencode_free_continue.enabled():
                    opencode_free_continue.run_once()
            except Exception as exc:  # best-effort watcher boundary
                print(f"opencode free-continue pass failed: {exc}")
            stop.wait(5.0)
        print(None)

    continue_worker = threading.Thread(target=run_opencode_free_continue,
                                       name="acc-opencode-free-continue", daemon=True)
    worker = threading.Thread(target=run, name="acc-status-publisher", daemon=True)
    starts_worker = threading.Thread(target=observe_starts, name="acc-workflow-starts", daemon=True)
    effort_worker = threading.Thread(target=observe_efforts, name="acc-reasoning-effort", daemon=True)
    optional_workers = (starts_worker, effort_worker, calibration, rates_worker, free_worker, continue_worker)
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
        worker.join(timeout=2.0)
        for optional in started_workers:
            optional.join(timeout=0.2)
    print(None)
