"""scripts/acc_model_status_bar.py — context slice.
"""
from __future__ import annotations
import sys

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
import acc_native
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant
from agent_workflow_status import (AWAITING_WORKFLOW_LABEL, INVESTIGATE_PHASE, WorkflowProgress,
                                   read_workflow_progress, read_workflow_request_time, workflow_interaction)
from agent_task_estimation import workflow_source
from session_worktree import latest_worktree_for_kind, linked_worktrees_for_kind, linked_worktree_root

# Read time, request time and shown prompts of each session.
_CONTEXT_PROMPT_CACHE: dict[tuple[str, str, str, str], tuple[float, int, tuple[str, bool, str]]] = {}


def _session_context_visible(
    row: dict[str, Any],
    observed_at: datetime | None = None,
) -> bool:
    """Return whether a published session row should include session context.

    Parameters: row - published or partially merged agent row; observed_at - optional UTC snapshot clock.
    Returns: True for running, future queued-reset, capacity-blocked, or unanswered-question rows.
    """
    print(f"row={object.__repr__(row)} observed_at={observed_at}")
    phase = str(row.get("phase") or "").strip().upper()
    if phase in RUNNING_PHASES:
        result = True
    elif row.get("model_at_capacity") is True:
        result = True
    elif taskbar_question(row):
        result = True
    else:
        reset_at = parse_iso_instant(row.get("queued_reset_at"))
        if reset_at is not None:
            reference = observed_at or datetime.now(timezone.utc)
            if reference.tzinfo is None:
                reference = reference.replace(tzinfo=timezone.utc)
            result = reset_at > reference
        else:
            result = False
    print(result)
    return result


def _latest_prompts(prompts: list[str]) -> tuple[str, bool, str]:
    """Pick the prompts that a row can show.

    Parameters: prompts - session prompts, oldest first.
    Returns: preview of the newest prompt, whether it sets a goal, and preview of the newest goal.
    """
    print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
    from session_prompt_history import compact_context_preview
    latest = goal = ""
    for item in reversed(prompts):
        text = item.strip()
        if not text or text.startswith(("<codex_internal_context", "<environment_context", "<INSTRUCTIONS>")):
            continue
        latest = latest or text
        if text.startswith("/goal "):
            goal = text[6:]
            break
    result = (compact_context_preview(latest) if latest else "", latest.startswith("/goal "),
              compact_context_preview(goal) if goal else "")
    print(f"found={bool(latest)} goal={bool(goal)}", file=sys.stderr)
    return result


def _session_context_presentation(
    registry_entry: dict[str, Any], goal_active: bool, *, refresh_prompt: bool = False,
) -> dict[str, Any]:
    """Read the exact session's goal state and current display text.

    Thin wrapper delegating to __session_context_presentation_impl.
    Parameters: registry_entry, goal_active, refresh_prompt.
    Returns: the __session_context_presentation_impl result.
    """
    print(f"session_id={registry_entry.get('id')} kind={registry_entry.get('kind')} goal_active={goal_active} refresh_prompt={refresh_prompt}", file=sys.stderr)
    _result = __session_context_presentation_impl(registry_entry, goal_active, refresh_prompt=refresh_prompt)
    print(f"goal_active={_result.get('goal_active')} context={'yes' if _result.get('session_context') else 'no'}", file=sys.stderr)
    return _result

def __session_context_presentation_impl(
    registry_entry: dict[str, Any], goal_active: bool, *, refresh_prompt: bool = False,
) -> dict[str, Any]:
    """Read the exact session's goal state and current display text.

    Parameters: registry_entry - session identity and account environment; goal_active - fallback goal observation;
        refresh_prompt - bypass the cached prompt list after a workflow notification.
    Returns: the published goal flag and bounded display context.
    """
    print(f"session_id={registry_entry.get('id')} kind={registry_entry.get('kind')} goal_active={goal_active} refresh_prompt={refresh_prompt}")
    kind = str(registry_entry.get("kind") or "").lower()
    runtime_id = str(registry_entry.get("runtime_session_id") or "").strip()
    env = registry_entry.get("launch_env") or {}
    env = env if isinstance(env, dict) else {}
    default_home = Path.home() / ".codex" if kind in {"codex", "qwen", "openrouter", "nvidia", "api"} else ""
    home = str(env.get("CODEX_HOME") or default_home).strip()
    from opencode_status import goal_objective
    objective = goal_objective(registry_entry) if kind == "opencode" and goal_active else ""
    goal_known = False
    if runtime_id and kind in {"codex", "qwen", "openrouter", "nvidia", "api", "grok"}:
        grok_home = env.get("GROK_HOME") or env.get("CODEX_HOME") or Path.home() / ".grok" if kind == "grok" else ""
        goal = acc_native.call(
            logger, "session_goal", codex_home=os.path.expanduser(home), grok_home=os.path.expanduser(str(grok_home)),
            thread=runtime_id, active=bool(goal_active),
        )
        goal_known, goal_active, objective = goal["known"], goal["active"], goal["objective"]
    if kind == "vibe":
        from session_prompt_history import compact_context_preview, vibe_prompt_context

        is_goal, prompt, _images = vibe_prompt_context(registry_entry)
        preview = compact_context_preview(prompt)
        context = {"kind": "goal" if is_goal else "prompt", "text": preview} if preview else None
        result = {"goal_active": is_goal or (context is None and goal_active), "session_context": context}
        print(f"goal_active={result['goal_active']} context={'yes' if context else 'no'} preview=<redacted length={len(preview)}>")
        return result
    from session_prompt_history import compact_context_preview
    context = None
    if objective.strip():
        context = {"kind": "goal", "text": compact_context_preview(objective)}
    else:
        from session_prompt_history import prompts_for_session
        cache_key = (kind, runtime_id, home or str(env.get("GROK_HOME") or ""), str(registry_entry.get("copy_prompt") or ""))
        cached = _CONTEXT_PROMPT_CACHE.get(cache_key)
        source = workflow_source(registry_entry)
        requested_at = read_workflow_request_time(source) if source is not None else 0
        now = time.monotonic()
        if refresh_prompt or cached is None or now - cached[0] >= 5 or cached[1] != requested_at:
            prompts = _latest_prompts(prompts_for_session(registry_entry))
            _CONTEXT_PROMPT_CACHE[cache_key] = (now, requested_at, prompts)
        else:
            prompts = cached[2]
        latest, latest_is_goal, goal_prompt = prompts
        if goal_active and goal_prompt:
            context = {"kind": "goal", "text": goal_prompt}
        elif latest and not (latest_is_goal and goal_known):
            context = {"kind": "prompt", "text": latest}
    result = {"goal_active": goal_active, "session_context": context}
    preview_length = len(context["text"]) if context else 0
    print(f"goal_active={goal_active} context={'yes' if context else 'no'} preview=<redacted length={preview_length}>")
    return result


def _display_worktree(
    pane_cwd: str,
    kind: str,
    runtime_id: str,
    project_path: str,
    codex_home: str = "",
) -> str:
    """Resolve the checkout a session row should display as its active worktree.

    Priority:
    1. A live pane cwd that is itself a linked worktree — the strongest signal
       for agents launched directly inside their worktree.
    2. The latest linked worktree resolved from the provider transcript. The
       monitor tick passes no pane probe, and a pane still sitting on the main
       checkout must not mask transcript evidence, so this wins whenever the
       probe is empty or not a linked worktree.
    3. The pane cwd or launch project path fallback.

    Parameters: pane_cwd - live pane cwd probe result (may be empty); kind -
        normalized agent kind; runtime_id - native session id; project_path -
        launch checkout; codex_home - Codex/Vibe home override.
    Returns: the worktree path to display, or the fallback path.
    """
    print(f"pane_cwd={pane_cwd} kind={kind} runtime_id={runtime_id} project_path={project_path} codex_home={codex_home}")
    if linked_worktree_root(pane_cwd):
        result = pane_cwd
        print(result)
        return result
    if runtime_id and project_path and kind in WORKTREE_TRANSCRIPT_KINDS:
        try:
            resolved = latest_worktree_for_kind(kind, runtime_id, project_path, codex_home)
        except Exception as exc:  # noqa: BLE001 - display stays best effort
            logger.warning(
                "display worktree resolution failed kind=%s session=%s: %s",
                kind,
                runtime_id,
                exc,
            )
            resolved = ""
        if resolved and (resolved != project_path or linked_worktree_root(resolved)):
            result = resolved
            print(result)
            return result
    result = pane_cwd or project_path
    print(result)
    return result
