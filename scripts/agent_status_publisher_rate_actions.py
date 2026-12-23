"""agent_status_publisher.py - move limited sessions on and time their spoken notice."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import codex_failover
from agent_phase_resolve import PHASE_RUNNING
from stale_pane_monitor import capture_pane_tail


def _failover_limited_sessions(
    entries: list[AgentStatusEntry], registry_rows: list[dict[str, Any]], quota: dict[str, Any], reference: datetime,
    base: Path, capture_pane: Callable[[str], str | None] | None, tmux_has_session: Callable[[str], bool] | None,
) -> None:
    """Move rate-limited sessions to another account; failures are logged only.

    Parameters: entries - this poll's lifecycle rows; registry_rows - ACC session rows; quota - rate-limit status;
        reference - poll clock; base - state directory; capture_pane - optional pane capture;
        tmux_has_session - optional live probe.
    Returns: None.
    """
    try:
        queued = {
            entry.tmux_name: entry.queued_reset_at.timestamp()
            for entry in entries
            if entry.phase == "RATE" and entry.phase_reason == "auto-continue-reset"
            and entry.queued_reset_at is not None
        }
        running = {
            entry.tmux_name for entry in entries
            if entry.running_before_quota and entry.phase in {PHASE_RUNNING, "RATE"}
        }
        sources = running.union(queued)
        failovers = codex_failover.auto_failover_once(
            [row for row in registry_rows if row.get("tmux_name") in sources],
            quota=quota,
            now=reference.timestamp(),
            root=base,
            tmux_has_session=tmux_has_session,
            queued_resets=queued,
            still_queued=lambda name: queued_reset_at(
                (capture_pane or capture_pane_tail)(name) or "", now=reference
            ) is not None,
        )
        for item in failovers:
            logger.info(
                "CLI auto failover session=%s from=%s to=%s status=%s",
                item.get("session_id"),
                item.get("from_instance"),
                item.get("to_instance"),
                item.get("status"),
            )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("CLI auto failover failed: %s", exc)


def _annotate_rate_speech(
    snapshot: dict[str, Any], state: dict[str, Any], registry_rows: list[dict[str, Any]], quiet: set[Any],
    quota: dict[str, Any], reference: datetime, capture_pane: Callable[[str], str | None] | None,
) -> None:
    """Add the turn start and speech deadline to audible rate-limited rows.

    Parameters: snapshot - mutable status snapshot; state - tracker state; registry_rows - ACC session rows;
        quiet - tmux names with speech disabled; quota - rate-limit status; reference - poll clock;
        capture_pane - optional pane capture.
    Returns: None.
    """
    registry_by_tmux = {
        str(row.get("tmux_name") or "").strip(): row for row in registry_rows or ()
    }
    for row in snapshot["entries"]:
        name = row.get("tmux_name")
        if row.get("phase") == "RATE" and name and name not in quiet and not name.startswith("acc-ratelimit-"):
            agent = state.get("agents", {}).get(row.get("run_token"))
            if agent:
                row["turn_started_at"] = agent.get("active_started_at") or ""
            row["rate_speech_deadline"] = rate_limit_announcement_deadline(
                row, quota, reference, capture=capture_pane or capture_pane_tail,
                model=_session_model_for_quota(
                    agent if isinstance(agent, dict) else None,
                    registry_by_tmux.get(str(name or "").strip()),
                ),
            )
