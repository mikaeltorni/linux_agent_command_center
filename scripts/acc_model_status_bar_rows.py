"""scripts/acc_model_status_bar.py — rows slice.
"""
from __future__ import annotations
import sys

from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from agent_model_catalog import display_model, split_model_effort
from agent_activity_age import TASK_COLORS, format_run_timer, task_estimate_label
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant
from rate_limit_timer import window_phase
from session_skills import session_skill_reads
from session_worktree import latest_worktree_for_kind, linked_worktrees_for_kind, linked_worktree_root




def _agent_row(
    row: dict[str, Any],
    registry_entry: dict[str, Any],
    *,
    observed_at: datetime,
    worktree_for: Callable[[str], str] | None,
    workspaces: dict[str, int] | None = None,
    project_tags: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a display row, suppressing completion from before a pending prompt.

    Thin wrapper delegating to __agent_row_impl.
    Parameters: row, registry_entry, observed_at, worktree_for, workspaces, project_tags.
    Returns: the __agent_row_impl result.
    """
    print(f"row={row}, registry_entry={registry_entry}, observed_at={observed_at}, worktree_for={worktree_for}, workspaces={workspaces}, project_tags={project_tags}", file=sys.stderr)
    _result = __agent_row_impl(row, registry_entry, observed_at=observed_at, worktree_for=worktree_for, workspaces=workspaces, project_tags=project_tags)
    print(_result, file=sys.stderr)
    return _result

def __agent_row_impl(
    row: dict[str, Any],
    registry_entry: dict[str, Any],
    *,
    observed_at: datetime,
    worktree_for: Callable[[str], str] | None,
    workspaces: dict[str, int] | None = None,
    project_tags: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a display row, suppressing completion from before a pending prompt.

    Parameters: row - lifecycle snapshot; registry_entry - owning session metadata;
        observed_at - lifecycle snapshot time;
        worktree_for - optional pane cwd probe; workspaces - project workspace map;
        project_tags - project label map.
    Returns: published taskbar row, including a capacity wait's elapsed time when known.
    """
    print(f"row={object.__repr__(row)} registry_entry={object.__repr__(registry_entry)} observed_at={observed_at} worktree_for={worktree_for} workspaces={workspaces} project_tags={project_tags}")
    kind = str(row.get("kind") or registry_entry.get("kind") or "").strip().lower()
    tmux_name = str(row.get("tmux_name") or "").strip()
    env = registry_entry.get("launch_env") if isinstance(registry_entry.get("launch_env"), dict) else {}
    codex_instance = None
    if kind == "codex":
        raw_instance = str(row.get("codex_instance") or env.get("ACC_CODEX_INSTANCE") or "").strip()
        if raw_instance.isdecimal() and int(raw_instance) > 0:
            codex_instance = int(raw_instance)
    pane_cwd = ""
    if worktree_for is not None and tmux_name:
        pane_cwd = (worktree_for(tmux_name) or "").strip()
    runtime_id = str(registry_entry.get("runtime_session_id") or "").strip()
    project_path = str(registry_entry.get("project_path") or "").strip()
    worktree = _display_worktree(
        pane_cwd,
        kind,
        runtime_id,
        project_path,
        str(env.get("CODEX_HOME") or ""),
    )
    linked_roots = (
        linked_worktrees_for_kind(
            kind,
            runtime_id,
            project_path,
            str(env.get("CODEX_HOME") or ""),
        )
        if runtime_id and kind in WORKTREE_TRANSCRIPT_KINDS
        else []
    )
    active_root = linked_worktree_root(worktree)
    if active_root and active_root not in linked_roots:
        linked_roots.append(active_root)
    linked_roots.sort()
    run_started_at = _published_timestamp(row.get("run_started_at"))
    phase = window_phase(
        str(row.get("phase") or "").strip().upper(),
        row.get("provider_exhausted"), str(row.get("idle_phase") or ""),
    )
    if "run_active" in row:
        run_active = bool(row.get("run_active"))
    else:
        run_active = phase in RUNNING_PHASES and bool(run_started_at)
    # A model picked in the TUI after launch is recorded live as
    # ``observed_model`` (and repaired into ``launch_command``), so it wins
    # over the launch-time env snapshot; Vibe records no observed model.
    model_source = (
        str(registry_entry.get("observed_model") or "").strip()
        or str(env.get("ACC_MODEL_NAME") or "").strip()
    )
    if not model_source and kind == "vibe":
        from session_prompt_history import vibe_session_model

        model_source = vibe_session_model(registry_entry)
    result = {
        "key": str(row.get("key") or ""),
        "kind": kind,
        "phase": phase,
        "phase_reason": str(row.get("phase_reason") or "").strip(),
        "active_turn": bool(row.get("active_turn")),
        "title": agent_title(registry_entry, kind),
        "project": str(registry_entry.get("project_name") or "").strip(),
        "worktree": worktree,
        "worktrees": linked_roots,
        "worktree_count": len(linked_roots),
        "branch": git_branch(worktree),
        "model": display_model(kind, model_source),
        "instance": str(env.get("ACC_INSTANCE") or "").strip(),
        "codex_instance": codex_instance,
        "tmux_name": tmux_name,
        "note_id": str(row.get("note_id") or tmux_name or row.get("key") or "").strip(),
        "session_id": str(registry_entry.get("id") or ""),
        "workspace": resolve_workspace(worktree, workspaces or {}) or 0,
        "project_tag": resolve_project_tag(worktree, project_tags or {}),
        "last_activity_at": str(row.get("last_activity_at") or ""),
        "last_worked_at": _published_timestamp(row.get("last_worked_at")),
        "ready_completed_at": _published_timestamp(row.get("ready_completed_at")),
        "run_started_at": run_started_at,
        "run_active": run_active,
        "workflow": None,
        "loaded_skills": (session_skill_reads([registry_entry])[0] if row.get("loaded_skills") is None
                          else row["loaded_skills"]),
        "task_time_estimate": row.get("task_time_estimate"),
        "goal_active": bool(row.get("goal_active")),
        "has_draft": bool(row.get("has_draft") or phase == "DRAFT"),
        "queued_reset_at": str(row.get("queued_reset_at") or "").strip(),
    }
    if row.get("model_at_capacity") is True:
        result["model_at_capacity"] = True
        elapsed = row.get("paused_elapsed_seconds")
        if type(elapsed) is int and elapsed >= 0:
            result["paused_elapsed_seconds"] = elapsed
    effort_source = str(row.get("reasoning_effort") or "").strip()
    if not effort_source and kind == "vibe":
        from session_prompt_history import vibe_session_effort

        effort_source = vibe_session_effort(registry_entry)
    if not effort_source:
        # Antigravity folds the effort tier into the model slug (gemini-4-neon-high).
        _, effort_source = split_model_effort(kind, model_source)
    if effort_source:
        result["reasoning_effort"] = effort_source
    category = str(row.get("category") or "")
    if category in TASK_COLORS:
        result.update(category=category, category_color=TASK_COLORS[category])
    result.update(_workflow_presentation(result, registry_entry, observed_at))
    if _session_context_visible(result, observed_at):
        result.update(_session_context_presentation(registry_entry, bool(result["goal_active"])))
    print(object.__repr__(result))
    return result


def _published_timestamp(value: Any) -> str:
    """Return a published ISO instant, or ``""`` when unknown."""
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat()
    return str(value or "").strip()


def format_agent_phase_label(
    agent: dict[str, Any],
    *,
    now: datetime | None = None,
) -> str:
    """Return the visible phase token for one model-status agent row.

    Parameters: agent - published model-status row; now - optional UTC clock.
    Returns: Active or paused task clock, unknown clock ``--:--``, or idle phase word.
    """
    print(f"agent={agent} now={now}")
    phase = str(agent.get("phase") or "").strip().upper() or "?"
    reset_at = parse_iso_instant(agent.get("queued_reset_at"))
    if reset_at is not None:
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        remaining = int((reset_at - reference).total_seconds())
        if remaining > 0:
            timer = f"-{format_run_timer(remaining)}"
            label = task_estimate_label(agent)
            result = f"{timer} · {label}" if label else timer
            print(result)
            return result
    paused = agent.get("paused_elapsed_seconds")
    if agent.get("model_at_capacity") is True and type(paused) is int and paused >= 0:
        result = f"{phase} · {format_run_timer(paused)}"
        print(result)
        return result
    if phase not in RUNNING_PHASES:
        print(phase)
        return phase
    started = parse_iso_instant(agent.get("run_started_at"))
    if started is None:
        print("--:--")
        return "--:--"
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    elapsed = int(max((reference - started).total_seconds(), 0))
    timer = format_run_timer(elapsed)
    label = task_estimate_label(agent)
    result = f"{timer} · {label}" if label else timer
    print(result)
    return result
