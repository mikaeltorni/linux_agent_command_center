"""agent_status_publisher.py — project/worktree path resolution and worktree change annotation.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Mapping

import acc_native
from acc_logging_utils import get_logger, log_call
from agent_activity_age import (
    TASK_COLORS,
    ActivityAgeBanner,
    activity_age_text,
    activity_ages_for_entries,
)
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
from session_worktree import latest_worktree_for_kind, workflow_review_worktrees




def newest_change_epochs(paths: Iterable[str]) -> dict[str, int]:
    """Tell when files in several checkouts last changed.

    Parameters: paths - checkouts; blank ones are ignored.
    Returns: epoch seconds per path, 0 when unknown.
    """
    paths = [str(path) for path in paths if path]
    print(f"paths={len(paths)}", file=sys.stderr)
    result = acc_native.call(logger, "change_times", paths=paths)
    print(f"result={len(result)}", file=sys.stderr)
    return result


def _worktree_path_for(
    registry_row: dict[str, Any] | None,
    agent: dict[str, Any] | None,
) -> str:
    """Resolve the linked worktree used by the session's latest tool activity.

    ACC launch metadata often points at a shared main checkout even when the
    agent's tools operate in a linked worktree. The provider transcript resolver
    validates those tool paths against live Git worktrees and falls back to the
    recorded launch checkout when no linked worktree is known.
    """
    row = registry_row if isinstance(registry_row, dict) else {}
    live_agent = agent if isinstance(agent, dict) else {}
    project_path = _project_path_for(row, live_agent)
    kind = str(row.get("kind") or live_agent.get("kind") or "").strip().lower()
    runtime_id = str(
        row.get("runtime_session_id") or live_agent.get("runtime_session_id") or ""
    ).strip()
    if not project_path or not runtime_id or kind not in _SESSION_WORKTREE_KINDS:
        return project_path

    launch_env = row.get("launch_env") or live_agent.get("launch_env") or {}
    codex_home = (
        str(launch_env.get("CODEX_HOME") or "")
        if isinstance(launch_env, dict)
        else ""
    )
    try:
        return latest_worktree_for_kind(kind, runtime_id, project_path, codex_home)
    except Exception as exc:  # noqa: BLE001 - keep the published status best effort
        logger.warning(
            "session worktree resolution failed kind=%s session=%s: %s",
            kind,
            runtime_id,
            exc,
        )
        return project_path


@log_call(logger)
def annotate_worktree_changes(
    rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Attach file-change times and local Git counts for each agent checkout.

    Parameters: rows - status rows with a worktree or project path; now - reference clock.
    Returns: the same rows with file-change fields and cached behind and unpushed counts.
    """
    print(f"rows={rows}, now={now}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    worktree_paths = [
        str(row.get("worktree_path") or row.get("project_path") or "")
        for row in rows
    ]
    epochs = newest_change_epochs(worktree_paths)
    _worktree_behind_cache.prime(worktree_paths)
    _review_commits_cache.prime(path for row in rows for path in row.get("review_worktrees", ()))
    for row in rows:
        worktree_path = str(
            row.get("worktree_path") or row.get("project_path") or ""
        ).strip()
        row["worktree_behind"] = _worktree_behind_cache.peek(worktree_path)
        review_paths = row.get("review_worktrees")
        if review_paths:
            commits = [_review_commits_cache.peek(path) for path in review_paths]
            ready = [value for value in commits if isinstance(value, frozenset)]
            row["worktree_unpushed"] = len(frozenset().union(*ready)) if ready else None
        else:
            row["worktree_unpushed"] = 0
        epoch = epochs.get(worktree_path, 0)
        if epoch > 0:
            row["last_change_at"] = datetime.fromtimestamp(
                epoch, timezone.utc
            ).isoformat()
            row["last_change_ago"] = activity_age_text(epoch, reference.timestamp())
        else:
            row["last_change_at"] = ""
            row["last_change_ago"] = ""
    print(rows)
    return rows


def worktree_annotated_rows(
    entries: list[AgentStatusEntry],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return published rows enriched with worktree change instants (best effort).

    A probe failure must never cost a terminal its outline or its snapshot, so
    the un-annotated rows are returned when the worktree cannot be read.

    Args:
        entries: Status rows for this tick.
        now: Reference clock.

    Returns:
        JSON-friendly rows, annotated when the probe succeeded.
    """
    rows = [entry.as_dict(now=now) for entry in entries]
    try:
        return annotate_worktree_changes(rows, now=now)
    except Exception as exc:  # noqa: BLE001 - probe is best effort
        logger.warning("worktree change probe unavailable: %s", exc)
        return rows


def running_for_handoff(decision: LifecycleDecision, kind: str, active_turn: bool) -> bool:
    """Require a submitted turn or positive live work on a hookless CLI.

    Parameters: decision - lifecycle before quota overrides; kind - runtime;
        active_turn - current native or tracker turn signal.
    Returns: whether this pane has running work eligible for automatic routing.
    """
    print(f"decision={decision} kind={kind} active_turn={active_turn}")
    result = decision.phase == PHASE_RUNNING and (
        active_turn or (kind != "codex" and decision.reason in POSITIVE_RUN_EVIDENCE_REASONS)
    )
    print(result)
    return result
