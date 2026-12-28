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
    worktree_for: Callable[[str], str] | None,
    workspaces: dict[str, int] | None = None,
    project_tags: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a display row, suppressing completion from before a pending prompt.

    Parameters: row - lifecycle snapshot; registry_entry - owning session metadata;
        worktree_for - optional pane cwd probe; workspaces - project workspace map;
        project_tags - project label map.
    Returns: published taskbar row, including a capacity wait's elapsed time when known.
    """
    print(f"row={object.__repr__(row)} registry_entry={object.__repr__(registry_entry)} worktree_for=<callback> workspaces=<private> project_tags=<private>", file=sys.stderr)
    kind = str(row.get("kind") or registry_entry.get("kind") or "").strip().lower()
    tmux_name = str(row.get("tmux_name") or "").strip()
    env = registry_entry.get("launch_env") if isinstance(registry_entry.get("launch_env"), dict) else {}
    account = str(row.get("codex_instance") or env.get("ACC_CODEX_INSTANCE") or "").strip()
    elapsed = row.get("paused_elapsed_seconds")
    subagents = row.get("active_subagents")
    pane = (worktree_for(tmux_name) or "").strip() if worktree_for is not None and tmux_name else ""
    runtime_id = str(registry_entry.get("runtime_session_id") or "").strip()
    project_path = str(registry_entry.get("project_path") or "").strip()
    home = str(env.get("CODEX_HOME") or "")
    worktree = _display_worktree(pane, kind, runtime_id, project_path, home)
    roots = (linked_worktrees_for_kind(kind, runtime_id, project_path, home)
             if runtime_id and kind in WORKTREE_TRANSCRIPT_KINDS else [])
    phase = window_phase(
        str(row.get("phase") or "").strip().upper(),
        row.get("provider_exhausted"), str(row.get("idle_phase") or ""),
    )
    model, effort = _row_model(kind, registry_entry, env, row.get("reasoning_effort"))
    fields = {
        "key": str(row.get("key") or ""),
        "kind": kind,
        "phase": phase,
        "phase_reason": str(row.get("phase_reason") or "").strip(),
        "active_turn": bool(row.get("active_turn")),
        "title": agent_title(registry_entry, kind),
        "project": str(registry_entry.get("project_name") or "").strip(),
        "worktree": worktree,
        "branch": git_branch(worktree),
        "model": model,
        "instance": str(env.get("ACC_INSTANCE") or "").strip(),
        "tmux_name": tmux_name,
        "note_id": str(row.get("note_id") or tmux_name or row.get("key") or "").strip(),
        "session_id": str(registry_entry.get("id") or ""),
        "workspace": resolve_workspace(worktree, workspaces or {}) or 0,
        "project_tag": resolve_project_tag(worktree, project_tags or {}),
        "last_activity_at": str(row.get("last_activity_at") or ""),
        "last_worked_at": _published_timestamp(row.get("last_worked_at")),
        "ready_completed_at": _published_timestamp(row.get("ready_completed_at")),
        "run_started_at": _published_timestamp(row.get("run_started_at")),
        "goal_active": bool(row.get("goal_active")),
        "queued_reset_at": str(row.get("queued_reset_at") or "").strip(),
    }
    result = acc_native.call(
        logger, "status_rows", action="row", fields=fields, roots=roots,
        active_root=linked_worktree_root(worktree), account=int(account) if account.isdecimal() else None,
        running=phase in RUNNING_PHASES, run_active=bool(row["run_active"]) if "run_active" in row else None,
        draft=bool(row.get("has_draft")), capacity=row.get("model_at_capacity") is True,
        elapsed=elapsed if type(elapsed) is int else None, category=str(row.get("category") or ""),
        colors=TASK_COLORS, effort=effort or "",
        active_subagents=subagents if type(subagents) is int and subagents > 0 else None,
    )
    result["loaded_skills"] = (session_skill_reads([registry_entry])[0] if row.get("loaded_skills") is None
                               else row["loaded_skills"])
    result["task_time_estimate"] = row.get("task_time_estimate")
    print("result=<private row>", file=sys.stderr)
    return result


def _row_model(kind, registry_entry, env, effort):
    """Read model and effort labels from the catalog and provider when needed.
    Parameters: kind - provider; registry_entry - session; env - launch settings; effort - observed tier.
    Returns: display label and reasoning tier.
    """
    print(f"kind={kind} registry_entry=<private> env=<private> effort=<private>", file=sys.stderr)
    model = str(registry_entry.get("observed_model") or "").strip() or str(env.get("ACC_MODEL_NAME") or "").strip()
    effort = str(effort or "").strip()
    if kind == "vibe":
        from session_prompt_history import vibe_session_effort, vibe_session_model

        model = model or vibe_session_model(registry_entry)
        effort = effort or vibe_session_effort(registry_entry)
    result = display_model(kind, model), effort or split_model_effort(kind, model)[1]
    print("result=<private model>", file=sys.stderr)
    return result


def _published_timestamp(value: Any) -> str:
    """Return a published ISO instant, or ``""`` when unknown.
    Parameters: value - datetime or existing timestamp text.
    Returns: UTC text for datetimes or trimmed text.
    """
    print("value=<timestamp>", file=sys.stderr)
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        result = moment.astimezone(timezone.utc).isoformat()
    else:
        result = str(value or "").strip()
    print("result=<timestamp>", file=sys.stderr)
    return result


def _model_clock(now: datetime | None) -> int:
    """Convert the model display clock to native time.
    Parameters: now - optional UTC clock reading.
    Returns: microseconds since the Unix epoch.
    """
    print(f"now={now}", file=sys.stderr)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    result = round(moment.timestamp() * 1_000_000)
    print(result, file=sys.stderr)
    return result


def format_agent_phase_label(
    agent: dict[str, Any],
    *,
    now: datetime | None = None,
) -> str:
    """Return the visible phase token for one model-status agent row.

    Parameters: agent - published model-status row; now - optional UTC clock.
    Returns: Active or paused task clock, unknown clock ``--:--``, or idle phase word.
    """
    print(f"agent=<redacted> now={now}", file=sys.stderr)
    result = acc_native.call(logger, "model_phase", agent=agent, now=_model_clock(now))
    print("result=<redacted phase>", file=sys.stderr)
    return result
