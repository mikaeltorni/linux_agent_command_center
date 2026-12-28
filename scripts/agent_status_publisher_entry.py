"""agent_status_publisher.py — attention pulse loading and the AgentStatusEntry dataclass.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping
from agent_activity_age import (
    TASK_COLORS,
    ActivityAgeBanner,
    activity_age_text,
    activity_ages_for_entries,
)
from agent_phase_resolve import run_phase_is_active




@dataclass
class AgentStatusEntry:
    """One published lifecycle status row for an ACC agent terminal.

    ``run_started_at`` is the harness-neutral start of the live run behind this
    terminal (None for a dead session, which must show no timer at all).
    ``last_worked_at`` is when this terminal's agent last worked, read from the
    durable work history so it survives the reboot that ends the agent record.
    ``session_started_at`` is when this terminal itself was created, which is
    the floor for its age: a window restored minutes ago cannot report the
    hours-old checkout it happens to sit in as its last activity.
    ``ready_completed_at`` requires positive completion proof and drives the
    once-only border glow; quiet-pane DONE estimates never set it.
    ``project_path`` preserves the launch checkout while ``worktree_path``
    tracks the linked checkout found in validated provider tool activity.
    """

    key: str
    phase: str
    last_activity_at: datetime
    run_token: str = ""
    kind: str = ""
    tmux_name: str = ""
    note_id: str = ""
    active_turn: bool = False
    phase_reason: str = ""
    project_color: tuple[int, int, int] | None = None
    codex_instance: str = ""
    project_path: str = ""
    worktree_path: str = ""
    review_worktrees: tuple[str, ...] = ()
    review_worktree_features: Mapping[str, str] = field(default_factory=dict)
    run_started_at: datetime | None = None
    task_started_at: datetime | None = None
    last_worked_at: datetime | None = None
    session_started_at: datetime | None = None
    goal_active: bool = False
    queued_reset_at: datetime | None = None
    # A confirmed end event, distinct from quiet-pane DONE estimates.
    ready_completed_at: datetime | None = None
    task_time_estimate: dict[str, Any] | None = None
    loaded_skills: list[str] | None = None
    reasoning_effort: str = ""
    live_reasoning_effort: str = ""
    paused_elapsed_seconds: int | None = None
    model_at_capacity: bool = False
    category: str = ""
    model: str = ""
    # Internal evidence only. A quota overlay can hide a running turn.
    running_before_quota: bool = False
    provider_exhausted: bool | None = None
    idle_phase: str = ""
    has_draft: bool = False
    active_subagents: int = 0

    def as_dict(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Serialize display state, task clocks, the selected model and reasoning label.

        Parameters: self - status entry; now - reference UTC time for derived ages.
        Returns: JSON-friendly status row with display state and task clocks.
        """
        print(f"self={object.__repr__(self)} now={now}")
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        activity = self.last_activity_at.astimezone(timezone.utc)
        payload: dict[str, Any] = {
            "key": self.key,
            "phase": self.phase,
            "last_activity_at": activity.isoformat(),
            "last_activity_ago": activity_age_text(
                int(activity.timestamp()), reference.timestamp()
            ),
            "project_path": self.project_path,
            "worktree_path": self.worktree_path or self.project_path,
            "run_token": self.run_token,
            "kind": self.kind,
            "tmux_name": self.tmux_name,
            "note_id": self.note_id,
            "active_turn": bool(self.active_turn),
            "ready_completed_at": (
                self.ready_completed_at.isoformat() if self.ready_completed_at else ""
            ),
            "phase_reason": self.phase_reason,
            "run_started_at": (
                self.run_started_at.astimezone(timezone.utc).isoformat()
                if self.run_started_at is not None
                else ""
            ),
            "task_started_at": self.task_started_at.isoformat() if self.task_started_at else "",
            "run_active": run_phase_is_active(self.phase)
            and self.run_started_at is not None,
            "last_worked_at": (
                self.last_worked_at.astimezone(timezone.utc).isoformat()
                if self.last_worked_at is not None
                else ""
            ),
            "session_started_at": (
                self.session_started_at.astimezone(timezone.utc).isoformat()
                if self.session_started_at is not None
                else ""
            ),
            # A goal-driven run recolors its timer (see agent_activity_age), so
            # consumers read the flag instead of re-scanning the pane.
            "goal_active": bool(self.goal_active),
            "queued_reset_at": (
                self.queued_reset_at.astimezone(timezone.utc).isoformat()
                if self.queued_reset_at is not None else ""
            ),
            "has_draft": bool(self.has_draft),
        }
        payload["review_worktrees"] = list(self.review_worktrees)
        if self.review_worktree_features:
            payload["review_worktree_features"] = dict(self.review_worktree_features)
        if self.paused_elapsed_seconds is not None:
            payload["paused_elapsed_seconds"] = self.paused_elapsed_seconds
        if self.model_at_capacity:
            payload["model_at_capacity"] = True
        if self.model:
            payload["model"] = self.model
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.task_time_estimate is not None:
            payload["task_time_estimate"] = self.task_time_estimate
        if self.loaded_skills is not None:
            payload["loaded_skills"] = self.loaded_skills
        if self.codex_instance:
            payload["codex_instance"] = self.codex_instance
        if self.provider_exhausted is not None:
            payload["provider_exhausted"] = self.provider_exhausted
        if self.idle_phase:
            payload["idle_phase"] = self.idle_phase
        if self.category in TASK_COLORS:
            payload["category"] = self.category
        if self.project_color is not None:
            payload["project_color"] = list(self.project_color)
        if run_phase_is_active(self.phase) and self.active_subagents > 0:
            payload["active_subagents"] = self.active_subagents
        print(payload)
        return payload


def _project_path_for(
    registry_row: dict[str, Any] | None,
    agent: dict[str, Any] | None,
) -> str:
    """Return the checkout recorded when the agent session was launched.

    The launch registry records the session's checkout (a shared-store
    worktree for worktree launches, otherwise the plain project). The live
    agent record is consulted only as a fallback for sessions the registry
    never learned a path for.

    Args:
        registry_row: ACC session registry row, or ``{}``.
        agent: Tracker agent record, or ``None``.

    Returns:
        A directory path, or ``""`` when neither source knows one.
    """
    for source in (registry_row or {}, agent or {}):
        if not isinstance(source, dict):
            continue
        for field in ("project_path", "cwd"):
            value = str(source.get(field) or "").strip()
            if value:
                return value
    return ""
