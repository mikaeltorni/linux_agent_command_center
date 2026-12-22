"""scripts/acc_model_status_bar.py — context slice.
"""
from __future__ import annotations
import sys

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from agent_run_start import parse_iso_instant
from agent_workflow_status import (AWAITING_WORKFLOW_LABEL, INVESTIGATE_PHASE, WorkflowProgress,
                                   read_workflow_progress, read_workflow_request_time, workflow_interaction)
from agent_task_estimation import workflow_source
from session_worktree import latest_worktree_for_kind, linked_worktrees_for_kind, linked_worktree_root




_CONTEXT_PROMPT_CACHE: dict[tuple[str, str, str, str], tuple[float, int, list[str]]] = {}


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
    elif phase == "ATTN" and str(row.get("phase_reason") or "").strip() == "awaiting-user-answer":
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
    if runtime_id and home and kind in {"codex", "qwen", "openrouter", "nvidia", "api", "grok"}:
        database = Path(home).expanduser() / "goals_1.sqlite"
        if database.is_file():
            try:
                with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=0.1)) as connection:
                    found = connection.execute(
                        "SELECT status, objective FROM thread_goals WHERE thread_id = ?", (runtime_id,),
                    ).fetchone()
                goal_known = True
                goal_active = bool(found and found[0] == "active")
                if goal_active and isinstance(found[1], str):
                    objective = found[1]
            except (OSError, sqlite3.Error, ValueError):
                pass
    if not objective and kind == "grok" and runtime_id and Path(runtime_id).name == runtime_id:
        grok_home = Path(str(env.get("GROK_HOME") or env.get("CODEX_HOME") or Path.home() / ".grok")).expanduser()
        try:
            for project in (grok_home / "sessions").glob("*"):
                path = project / runtime_id / "goal" / "state.json"
                if path.is_file():
                    state = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(state, dict) and state.get("status"):
                        goal_known = True
                        goal_active = state["status"] == "active"
                        if goal_active:
                            objective = str(state.get("objective") or state.get("goal") or "")
                    break
        except (OSError, ValueError, TypeError):
            pass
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
            prompts = prompts_for_session(registry_entry)
            _CONTEXT_PROMPT_CACHE[cache_key] = (now, requested_at, prompts)
        else:
            prompts = cached[2]
        visible = [item.strip() for item in prompts if isinstance(item, str) and item.strip() and not item.lstrip().startswith(("<codex_internal_context", "<environment_context", "<INSTRUCTIONS>"))]
        if visible:
            latest = visible[-1]
            goal_prompt = next((item[6:] for item in reversed(visible) if item.startswith("/goal ")), "") if goal_active else ""
            if goal_prompt:
                context = {"kind": "goal", "text": compact_context_preview(goal_prompt)}
            elif not (latest.startswith("/goal ") and goal_known):
                context = {"kind": "prompt", "text": compact_context_preview(latest)}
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
