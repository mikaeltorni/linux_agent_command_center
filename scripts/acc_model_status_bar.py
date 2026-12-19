#!/usr/bin/env python3
"""Provider-grouped payload for the ACC model status bar dock indicator.

The tracker monitor already publishes per-agent lifecycle rows to
``agent_status_snapshot.json``. That document is keyed by tmux/note id and is
tuned for outline painting, so a desktop indicator would have to re-join it
against the session registry on every redraw. This module owns that join once
and publishes a small, provider-grouped document
(``model_status_bar.json``) that a GNOME Shell extension can read directly:

* one row per provider (Codex, Claude, Grok, Qwen, …) with the number of live
  and currently running agents plus the symbolic icon name to render,
* ``harness_rates``: per-harness estimated tokens-per-second from local CLI
  usage records (independent of Phrase Automation; numbered instances share a
  harness), and
* one nested row per agent with its phase, live-run start (``run_started_at`` /
  ``run_active`` — the same instant the top-right ActivityAgeBanner uses),
  work-history time (``last_worked_at``) and confirmed completion identity
  (``ready_completed_at`` — empty until a turn really finishes),
  summarized title, Phrase Automation project tag, worktree path, git branch,
  model name, and tmux session name for the click-through menu. The visible
  ``RUNNING`` word is replaced by that compact clock when a timer exists.

Consumers:
    agent-command-center model-status [--json|--plain]
    ~/.local/share/gnome-shell/extensions/acc-model-status@local

The payload is written from the same monitor tick that writes the status
snapshot, so it costs one extra JSON write per tick and no extra subprocesses.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger, log_call
from acc_token_usage import (
    active_harness_rates,
    build_published_harness_rates,
    format_compact_tokens,
)
from agent_model_catalog import display_model
from agent_activity_age import TASK_COLORS, format_run_timer, task_estimate_label
from agent_run_start import parse_iso_instant
from agent_workflow_status import (AWAITING_WORKFLOW_LABEL, INVESTIGATE_PHASE, WorkflowProgress,
                                   read_workflow_progress, read_workflow_request_time, workflow_interaction)
from agent_task_estimation import workflow_source
from rate_limit_timer import window_phase
from session_skills import session_skill_reads
from codex_account_instances import REGISTRY_NAME
from session_worktree import latest_worktree_for_kind, linked_worktrees_for_kind, linked_worktree_root
from tracker_project_context import window_title_description

logger = get_logger(__name__)

PAYLOAD_FILENAME = "model_status_bar.json"

# Agent kinds whose native transcripts expose a linked worktree through
# structured tool inputs. Shared by the display-worktree fallback and the
# per-session ``worktrees`` list so both always agree on the supported set.
WORKTREE_TRANSCRIPT_KINDS = frozenset(
    {"antigravity", "codex", "qwen", "openrouter", "nvidia", "api", "claude", "grok", "vibe"}
)

# Phases published by agent_status_publisher. RUNNING means the agent is
# actively working on a turn; the others are live-but-idle states that still
# belong in the menu (the user wants to see what each terminal is doing).
RUNNING_PHASES = frozenset({"RUNNING"})
ATTENTION_PHASES = frozenset({"WAITING", "INTERRUPTED"})

# Provider metadata, ordered as the indicator renders it. ``icon`` is the
# symbolic icon base name shipped with the extension; ``label`` is the
# human-facing provider name used in the menu header and tooltips.
PROVIDERS: tuple[dict[str, str], ...] = (
    {"kind": "claude", "label": "Claude", "icon": "acc-provider-claude-symbolic"},
    {"kind": "codex", "label": "Codex", "icon": "acc-provider-codex-symbolic"},
    {"kind": "grok", "label": "Grok", "icon": "acc-provider-grok-symbolic"},
    {"kind": "qwen", "label": "Qwen", "icon": "acc-provider-qwen-symbolic"},
    {"kind": "openrouter", "label": "OpenRouter", "icon": "acc-provider-openrouter-symbolic"},
    {"kind": "nvidia", "label": "NVIDIA", "icon": "acc-provider-nvidia-symbolic"},
    {"kind": "opencode", "label": "OpenCode", "icon": "acc-provider-opencode-symbolic"},
    {"kind": "antigravity", "label": "Antigravity", "icon": "acc-provider-antigravity-symbolic"},
    {"kind": "cline", "label": "Cline", "icon": "acc-provider-cline-symbolic"},
    {"kind": "api", "label": "API", "icon": "acc-provider-api-symbolic"},
)
_PROVIDER_BY_KIND = {entry["kind"]: entry for entry in PROVIDERS}
_PROVIDER_ORDER = {entry["kind"]: index for index, entry in enumerate(PROVIDERS)}
_UNKNOWN_ICON = "acc-provider-generic-symbolic"

MAX_TITLE_CHARS = 140

# phrase_automation launch environment key naming the notes document that owns
# the project catalog (project → GNOME workspace placement).
NOTES_FILE_ENV = "PHRASE_AUTOMATION_NOTES_FILE"
# Shared worktree store directory name and the branch-type separator used in
# worktree directory names (``<repo>-wt-<type-feature>``); both are needed to
# map a linked worktree back to the canonical checkout the catalog knows.
WORKTREE_STORE_DIR = ".worktrees"
WORKTREE_NAME_SEPARATOR = "-wt-"

# notes_file path → (mtime, project path → workspace, project path → label).
# Keeps the monitor tick free of repeated JSON reads of a document that changes
# rarely while sharing one parse between workspace and tag lookups.
_PROJECT_CACHE: dict[str, tuple[object, dict[str, int], dict[str, str]]] = {}


def provider_meta(kind: str) -> dict[str, str]:
    """Return icon/label metadata for an agent kind.

    Args:
        kind: Agent runtime kind (``claude``, ``codex``, …).

    Returns:
        Metadata dict with ``kind``, ``label``, and ``icon``. Unknown kinds get
        a generic icon and a title-cased label so new providers still appear.
    """
    key = (kind or "").strip().lower()
    known = _PROVIDER_BY_KIND.get(key)
    if known:
        return dict(known)
    return {"kind": key or "unknown", "label": (key or "unknown").title(), "icon": _UNKNOWN_ICON}


def payload_path(state_dir: Path | None = None) -> Path:
    """Return the published model-status-bar document path."""
    from agent_status_publisher import default_state_dir

    return (state_dir or default_state_dir()) / PAYLOAD_FILENAME


def git_branch(worktree: str) -> str:
    """Return the checked-out branch for a worktree path without running git.

    Reads ``.git`` (directory or worktree gitdir pointer file) and parses
    ``HEAD``. This keeps the monitor tick subprocess-free.

    Args:
        worktree: Absolute path of a repository or linked worktree.

    Returns:
        Branch name, a short detached-HEAD sha, or an empty string when the
        path is not a git checkout.
    """
    path = (worktree or "").strip()
    if not path:
        return ""
    try:
        git_path = Path(path) / ".git"
        if git_path.is_file():
            pointer = git_path.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                return ""
            git_dir = Path(pointer.split(":", 1)[1].strip())
            if not git_dir.is_absolute():
                git_dir = (Path(path) / git_dir).resolve()
        elif git_path.is_dir():
            git_dir = git_path
        else:
            return ""
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.debug("git branch read failed worktree=%s: %s", path, exc)
        return ""
    if head.startswith("ref:"):
        return head.split("/", 2)[-1].strip()
    return head[:10]


def _project_maps(notes_file: str) -> tuple[dict[str, int], dict[str, str]]:
    """Cache effective workspace and tag maps from the shared project catalog.

    Parameters: notes_file - optional legacy notes document.
    Returns: workspace and tag maps invalidated by either metadata file changing.
    """
    print(f"notes_file={notes_file}")
    from acc_project_registry import project_rows, registry_path

    path = (notes_file or "").strip()
    shared_path = registry_path()
    tokens = []
    for candidate in (Path(path) if path else None, shared_path):
        try:
            stat = candidate.stat() if candidate is not None else None
            tokens.append((stat.st_mtime_ns, stat.st_size, stat.st_ino) if stat else None)
        except OSError:
            tokens.append(None)
    token = tuple(tokens)
    key = f"{path}\0{shared_path}"
    cached = _PROJECT_CACHE.get(key)
    if cached is not None and cached[0] == token:
        result = (cached[1], cached[2])
        print(result)
        return result
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        document = {}
    legacy = document.get("projects", []) if isinstance(document, dict) else []
    if not isinstance(legacy, list):
        legacy = []
    legacy = [project for project in legacy if isinstance(project, dict)]
    try:
        projects = project_rows(legacy)
    except (OSError, ValueError):
        projects = legacy
    workspaces: dict[str, int] = {}
    tags: dict[str, str] = {}
    for project in projects:
        workspace = project.get("workspace")
        tag = str(project.get("label") or "").strip()
        project_path = str(project.get("path") or "").strip().rstrip("/")
        if not project_path:
            continue
        if isinstance(workspace, int) and not isinstance(workspace, bool):
            workspaces[project_path] = workspace
        if tag:
            tags[project_path] = tag
    _PROJECT_CACHE[key] = (token, workspaces, tags)
    result = (workspaces, tags)
    print(result)
    return result


def _workspace_map(notes_file: str) -> dict[str, int]:
    """Return the cached ``project path → workspace`` compatibility view."""
    return _project_maps(notes_file)[0]


def canonical_repo_path(path: str) -> str:
    """Map a linked worktree path back to its canonical repository checkout.

    ``/home/mk/projects/.worktrees/<repo>-wt-<task>`` belongs to the project
    checked out at ``/home/mk/projects/<repo>``, which is the path the notes
    catalog knows. Paths outside a ``.worktrees`` store are returned unchanged.

    Args:
        path: Absolute worktree or repository path.

    Returns:
        The canonical repository path, or ``path`` when it is not a worktree.
    """
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parts = Path(cleaned).parts
    if WORKTREE_STORE_DIR not in parts:
        return cleaned
    index = parts.index(WORKTREE_STORE_DIR)
    if index + 1 >= len(parts):
        return cleaned
    repo = parts[index + 1].split(WORKTREE_NAME_SEPARATOR, 1)[0]
    if not repo:
        return cleaned
    return str(Path(*parts[:index], repo))


def resolve_workspace(path: str, mapping: dict[str, int]) -> int | None:
    """Return the workspace number owning a repository or worktree path.

    Args:
        path: Agent worktree or project path.
        mapping: ``project path → workspace`` map from :func:`_workspace_map`.

    Returns:
        The workspace number, or ``None`` when no project claims the path.
    """
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned or not mapping:
        return None
    for candidate in (cleaned, canonical_repo_path(cleaned)):
        if not candidate:
            continue
        current = Path(candidate)
        for ancestor in (current, *current.parents):
            workspace = mapping.get(str(ancestor))
            if workspace is not None:
                return workspace
    return None


def resolve_project_tag(path: str, mapping: dict[str, str]) -> str:
    """Return the Phrase Automation label owning a repo or worktree path.

    Args:
        path: Agent worktree or project path.
        mapping: ``project path → label`` map from :func:`_project_maps`.

    Returns:
        The persisted compact project label, or an empty string when no
        project claims the path.
    """
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned or not mapping:
        return ""
    for candidate in (cleaned, canonical_repo_path(cleaned)):
        if not candidate:
            continue
        current = Path(candidate)
        for ancestor in (current, *current.parents):
            tag = mapping.get(str(ancestor))
            if tag:
                return tag
    return ""


def project_maps_for_registry(
    registry_rows: Iterable[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, str]]:
    """Merge project workspace/tag maps from every notes document in use.

    Agents launched from phrase_automation carry the notes document they belong
    to in ``PHRASE_AUTOMATION_NOTES_FILE``; raw launches carry nothing. Merging
    every distinct document referenced by the registry (plus the ambient
    environment) lets raw-launched agents still resolve a workspace.

    Args:
        registry_rows: ACC session registry rows.

    Returns:
        Combined ``(workspaces, tags)`` maps (first document wins per field).
    Parameters: registry_rows - tracked session records.
    Returns: combined workspace and tag maps with shared ACC metadata priority.
    """
    print(f"registry_rows={object.__repr__(registry_rows)}")
    merged_workspaces: dict[str, int] = {}
    merged_tags: dict[str, str] = {}
    seen: set[str] = set()
    candidates: list[str] = [""]
    ambient = (os.environ.get(NOTES_FILE_ENV) or "").strip()
    if ambient:
        candidates.append(ambient)
    for row in registry_rows or []:
        if not isinstance(row, dict):
            continue
        env = row.get("launch_env")
        if not isinstance(env, dict):
            continue
        notes_file = str(env.get(NOTES_FILE_ENV) or "").strip()
        if notes_file:
            candidates.append(notes_file)
    for notes_file in candidates:
        if notes_file in seen:
            continue
        seen.add(notes_file)
        workspaces, tags = _project_maps(notes_file)
        for project_path, workspace in workspaces.items():
            merged_workspaces.setdefault(project_path, workspace)
        for project_path, tag in tags.items():
            merged_tags.setdefault(project_path, tag)
    print((merged_workspaces, merged_tags))
    return merged_workspaces, merged_tags


def workspace_map_for_registry(registry_rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Return the compatibility workspace-only view of the merged catalog."""
    return project_maps_for_registry(registry_rows)[0]


def _row_as_dict(entry: Any) -> dict[str, Any]:
    """Normalize an AgentStatusEntry or snapshot row into a plain dict."""
    if isinstance(entry, dict):
        return dict(entry)
    as_dict = getattr(entry, "as_dict", None)
    if callable(as_dict):
        return dict(as_dict())
    return {}


def _registry_by_tmux(registry_rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index session registry rows by their tmux session name."""
    indexed: dict[str, dict[str, Any]] = {}
    for row in registry_rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("tmux_name") or "").strip()
        if name:
            indexed[name] = row
    return indexed


def _clean_title(text: str) -> str:
    """Collapse whitespace and clip a title to the menu-safe length."""
    collapsed = " ".join((text or "").split())
    if len(collapsed) > MAX_TITLE_CHARS:
        return collapsed[: MAX_TITLE_CHARS - 1].rstrip() + "…"
    return collapsed


def agent_title(registry_entry: dict[str, Any], kind: str) -> str:
    """Return the human-facing title for one agent row.

    Prefers the OpenRouter-summarized registry ``summary`` (the same label the
    session browser shows), formatted by the same description owner as window
    titles. Missing summaries fall back to the agent label and project name.

    Parameters: registry_entry - optional session metadata; kind - runtime kind
        for the last-resort placeholder.
    Returns: the window's shared description, or a nonempty identity fallback.
    """
    print(f"registry_entry={registry_entry} kind={kind}")
    entry = registry_entry or {}
    summary = str(entry.get("summary") or "").strip()
    if summary and summary != f"({kind})":
        result = window_title_description(summary)
        print(result)
        return result
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    label = _clean_title(str(env.get("CODEX_AGENT_LABEL") or ""))
    if label:
        print(label)
        return label
    project = _clean_title(str(entry.get("project_name") or ""))
    if project:
        print(project)
        return project
    result = f"({kind or 'agent'})"
    print(result)
    return result


def agent_workflow_payload(registry_entry: dict[str, Any]) -> dict[str, Any]:
    """Publish measured plan progress or an explicit awaiting-plan track.

    Parameters: registry_entry - session metadata owning the launch plan path.
    Returns: task progress payload independent of task worktree availability.
    """
    print(f"registry_entry={registry_entry}")
    source = workflow_source(registry_entry)
    progress = read_workflow_progress(source) if source is not None else WorkflowProgress()
    completed, total = progress.counts
    if not total and not progress.tasks:
        result = {"label": progress.label if progress.awaiting_update or progress.interaction_mode else "Awaiting plan", "available": False,
                  "completed": 0, "total": 0, "fraction": 0,
                  "phase_completed": 0, "phase_total": 0,
                  "segments": [{"phase": INVESTIGATE_PHASE,
                                "status": "in_progress" if progress.awaiting_update else "pending"}]}
        if progress.interaction_mode:
            result['interaction'] = workflow_interaction(progress)
            result['task_complete'] = False
        print(result)
        return result
    segments = []
    for phase, status in progress.tasks:
        steps = [s for s in progress.microsteps if s.phase == phase and s.status != "skipped"]
        if steps and (status != "skipped" or phase in progress.unreported):
            for step in steps:
                segment = {"phase": phase, "status": step.status}
                if step.stage in {"3.1", "3.2", "3.3"}:
                    segment.update(feature=step.feature, stage=step.stage)
                segments.append(segment)
        else:
            segments.append({"phase": phase, "status": status})
    phase_completed, phase_total = progress.phase_counts(progress.stage)
    if not phase_total:
        phase_completed, phase_total = completed, total
    result = {"label": progress.label, "available": True, "completed": completed, "total": total,
            "fraction": completed / total if total else 0, "segments": segments,
            "phase_completed": phase_completed, "phase_total": phase_total}
    if progress.interaction_mode:
        result['interaction'] = workflow_interaction(progress)
        result['task_complete'] = all(status in {'complete', 'skipped'} for _, status in progress.tasks)
    if progress.skipped_text:
        result['skipped_text'] = progress.skipped_text
    print(result)
    return result


def _workflow_presentation(
    row: dict[str, Any], registry_entry: dict[str, Any], observed_at: datetime | None,
) -> dict[str, Any]:
    """Project fresh workflow data without changing tracker lifecycle records.

    Parameters: row - current display or lifecycle fields; registry_entry - owning
        session with its private workflow path; observed_at - lifecycle snapshot time.
    Returns: workflow and completion fields for this display observation.
    """
    print(f"row={row} registry_entry={registry_entry} observed_at={observed_at}")
    workflow = agent_workflow_payload(registry_entry)
    awaiting_prompt = (not workflow["available"]
                       and workflow["label"] == AWAITING_WORKFLOW_LABEL)
    phase = str(row.get("phase") or "").upper()
    completed_at = parse_iso_instant(row.get("ready_completed_at"))
    source = workflow_source(registry_entry)
    requested_at_ns = read_workflow_request_time(source) if source is not None else 0
    # An idle observation can lack confirmed completion, for example after
    # restoring a terminal. Its timestamp still supersedes older requests.
    done_at = completed_at or observed_at
    stale_completion = (phase == "DONE" and done_at is not None
                        and requested_at_ns > int(done_at.timestamp() * 1_000_000_000))
    result = {
        "phase": "RUNNING" if stale_completion else phase,
        "ready_completed_at": "" if stale_completion else _published_timestamp(row.get("ready_completed_at")),
        "run_started_at": "" if stale_completion else _published_timestamp(row.get("run_started_at")),
        "workflow": None if (phase == "DONE" and not stale_completion and row.get("ready_completed_at")
                             and not (workflow.get('interaction', {}).get('mode') == 'question'
                                      or (workflow.get('available') and workflow.get('task_complete') is False))
                             and not (workflow.get('skipped_text')
                                      and workflow['label'] in {'Complete', 'Interrupted'})) else workflow,
        "task_time_estimate": None if awaiting_prompt else row.get("task_time_estimate"),
    }
    print(result)
    return result


def _refresh_payload_workflows(
    payload: dict[str, Any], registry_rows: Iterable[dict[str, Any]], *, refresh_prompt: bool = False,
) -> bool:
    """Refresh scoped workflow and context fields before atomic publication.

    Parameters: payload - taskbar document; registry_rows - sessions owning the
        plans to refresh; refresh_prompt - reread the transcript at a workflow notification.
    Returns: True when a matched session's display fields changed.
    """
    print(f"payload={object.__repr__(payload)} registry_rows={object.__repr__(registry_rows)} refresh_prompt={refresh_prompt}")
    registry = {str(row.get("id") or ""): row for row in registry_rows if row.get("id")}
    observed_at = parse_iso_instant(payload.get("lifecycle_observed_at") or payload.get("updated_at"))
    changed = False
    for provider in payload.get("providers") or []:
        for agent in provider.get("agents") or []:
            owner = registry.get(str(agent.get("session_id") or ""))
            if owner is None:
                continue
            fields = _workflow_presentation(agent, owner, observed_at)
            if fields["phase"] in RUNNING_PHASES:
                fields.update(_session_context_presentation(
                    owner, bool(agent.get("goal_active")), refresh_prompt=refresh_prompt,
                ))
            elif agent.get("session_context") is not None:
                fields["session_context"] = None
            if any(agent.get(key) != value for key, value in fields.items()):
                agent.update(fields)
                changed = True
        provider["running"] = sum(agent.get("phase") in RUNNING_PHASES for agent in provider.get("agents") or [])
    payload["total_running"] = sum(provider.get("running", 0) for provider in payload.get("providers") or [])
    print(changed)
    return changed


_CONTEXT_PROMPT_CACHE: dict[tuple[str, str, str, str], tuple[float, int, list[str]]] = {}


def _session_context_presentation(
    registry_entry: dict[str, Any], goal_active: bool, *, refresh_prompt: bool = False,
) -> dict[str, Any]:
    """Read the exact session's goal state and current display text.

    Parameters: registry_entry - session identity and account environment; goal_active - fallback goal observation;
        refresh_prompt - bypass the cached prompt list after a workflow notification.
    Returns: the published goal flag and bounded display context.
    """
    print(f"registry_entry={object.__repr__(registry_entry)} goal_active={goal_active} refresh_prompt={refresh_prompt}")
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
        from session_prompt_history import vibe_prompt_context

        is_goal, prompt, images = vibe_prompt_context(registry_entry)
        marker = f"🖼 {','.join(map(str, range(1, images + 1)))}" if images else ""
        preview = " ".join(f"{marker} {prompt}".split())[:240]
        context = {"kind": "goal" if is_goal else "prompt", "text": preview} if preview else None
        result = {"goal_active": is_goal or (context is None and goal_active), "session_context": context}
        print(object.__repr__(result))
        return result
    from session_prompt_history import compact_context_images
    context = None
    if objective.strip():
        context = {"kind": "goal", "text": " ".join(compact_context_images(objective).split())[:240]}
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
                context = {"kind": "goal", "text": " ".join(compact_context_images(goal_prompt).split())[:240]}
            elif not (latest.startswith("/goal ") and goal_known):
                context = {"kind": "prompt", "text": " ".join(compact_context_images(latest).split())[:240]}
    result = {"goal_active": goal_active, "session_context": context}
    print(object.__repr__(result))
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
        or str(env.get("CODEX_AGENT_MODEL_NAME") or "").strip()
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
        "instance": str(env.get("CODEX_AGENT_INSTANCE") or "").strip(),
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
        "loaded_skills": session_skill_reads(registry_entry),
        "task_time_estimate": row.get("task_time_estimate"),
        "goal_active": bool(row.get("goal_active")),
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
    if effort_source:
        result["reasoning_effort"] = effort_source
    category = str(row.get("category") or "")
    if category in TASK_COLORS:
        result.update(category=category, category_color=TASK_COLORS[category])
    result.update(_workflow_presentation(result, registry_entry, observed_at))
    if result["phase"] in RUNNING_PHASES:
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


@log_call(logger)
def build_model_status_payload(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    worktree_for: Callable[[str], str] | None = None,
    harness_rates: list[dict[str, Any]] | None = None,
    codex_instance_count: int = 1,
) -> dict[str, Any]:
    """Group live agent status rows by provider for the dock indicator.

    Parameters: entries - lifecycle objects or published snapshot rows;
        registry_rows - ACC sessions owning display metadata; now - reference
        clock; worktree_for - optional live pane cwd probe (defaults to the
        registered project path); harness_rates - optional per-harness token
        rates; codex_instance_count - registered ChatGPT accounts for CX colors.
    Returns: A JSON-ready document with ``providers`` (each holding ``agents``),
        ``harness_rates``, ``total_live``, ``total_running``, and the lifecycle observation time.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} worktree_for={worktree_for} harness_rates={harness_rates} codex_instance_count={codex_instance_count}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    registry_list = list(registry_rows or [])
    registry = _registry_by_tmux(registry_list)
    workspaces, project_tags = project_maps_for_registry(registry_list)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries or []:
        row = _row_as_dict(entry)
        if not row:
            continue
        tmux_name = str(row.get("tmux_name") or "").strip()
        registry_entry = registry.get(tmux_name, {})
        agent = _agent_row(
            row,
            registry_entry,
            observed_at=reference,
            worktree_for=worktree_for,
            workspaces=workspaces,
            project_tags=project_tags,
        )
        if not agent["kind"]:
            continue
        grouped.setdefault(agent["kind"], []).append(agent)

    providers: list[dict[str, Any]] = []
    total_live = 0
    total_running = 0
    for kind in sorted(grouped, key=lambda item: (_PROVIDER_ORDER.get(item, len(PROVIDERS)), item)):
        agents = sorted(
            grouped[kind],
            key=lambda agent: (agent["phase"] not in RUNNING_PHASES, agent["title"].lower()),
        )
        running = sum(1 for agent in agents if agent["phase"] in RUNNING_PHASES)
        attention = sum(1 for agent in agents if agent["phase"] in ATTENTION_PHASES)
        meta = provider_meta(kind)
        providers.append(
            {
                "kind": kind,
                "label": meta["label"],
                "icon": meta["icon"],
                "live": len(agents),
                "running": running,
                "attention": attention,
                "worktree_count": len({root for agent in agents for root in agent["worktrees"]}),
                "agents": agents,
            }
        )
        total_live += len(agents)
        total_running += running
    observed_at = reference.astimezone(timezone.utc).isoformat()
    payload = {
        "updated_at": observed_at,
        "lifecycle_observed_at": observed_at,
        "providers": providers,
        "harness_rates": list(harness_rates or []),
        "codex_instance_count": max(1, codex_instance_count),
        "total_live": total_live,
        "total_running": total_running,
    }
    live_clocks = sum(
        1
        for provider in providers
        for agent in provider.get("agents") or []
        if agent.get("run_active") and agent.get("run_started_at")
    )
    logger.debug(
        "model status payload built providers=%s live=%s running=%s live_clocks=%s",
        len(providers),
        total_live,
        total_running,
        live_clocks,
    )
    print(object.__repr__(payload))
    return payload


def empty_payload(now: datetime | None = None) -> dict[str, Any]:
    """Return a well-formed payload with no providers (nothing running)."""
    reference = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {
        "updated_at": reference.isoformat(),
        "providers": [],
        "harness_rates": [],
        "codex_instance_count": 1,
        "total_live": 0,
        "total_running": 0,
    }



@contextmanager
def _model_payload_lock(target: Path):
    """Serialize only the brief taskbar document read/write transaction.

    Parameters: target - taskbar document destination.
    Returns: context holding its local UI file lock.
    """
    print(f"target={target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix(target.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield
    print(None)


def _write_model_document(payload: dict[str, Any], target: Path) -> Path:
    """Atomically replace a taskbar document under its caller's UI lock.

    Parameters: payload - fresh display document; target - destination path.
    Returns: written destination.
    """
    print(f"payload={object.__repr__(payload)} target={target}")
    document = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(document, encoding="utf-8")
    os.replace(temporary, target)
    print(target)
    return target


def write_model_status_payload(
    payload: dict[str, Any],
    *,
    path: Path | None = None,
    registry_rows: Iterable[dict[str, Any]] | None = None,
) -> Path:
    """Publish taskbar rows with workflow freshness checked at write time.

    Parameters: payload - display document; path - optional destination;
        registry_rows - owning sessions for a final UI-only freshness check.
    Returns: written taskbar document path.
    """
    print(f"payload={object.__repr__(payload)} path={path} registry_rows={object.__repr__(registry_rows)}")
    target = path or payload_path()
    with _model_payload_lock(target):
        if registry_rows is not None:
            _refresh_payload_workflows(payload, registry_rows)
        result = _write_model_document(payload, target)
    print(result)
    return result


def publish_workflow_request(registry_entry: dict[str, Any], *, state_dir: Path | None = None) -> bool:
    """Push one prompt's UI fields without waiting for a full publisher tick.

    Parameters: registry_entry - session owning the submitted prompt; state_dir -
        optional tracker directory containing an existing taskbar payload.
    Returns: True when an existing owning display row was updated.
    """
    print(f"registry_entry={registry_entry} state_dir={state_dir}")
    target = payload_path(state_dir)
    if not target.exists():
        print(False)
        return False
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        changed = _refresh_payload_workflows(payload, [registry_entry], refresh_prompt=True)
        if changed:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(changed)
    return changed


def _rename_row_matches(agent: dict[str, Any], session_id: str, tmux_name: str, note_id: str) -> bool:
    """Check whether one payload row belongs to the renamed session.

    Parameters: agent - one published provider agent row; session_id - stable
        ACC id; tmux_name - wrapped tmux session name; note_id - outline id.
    Returns: True when any known identity matches the row.
    """
    print(f"agent={object.__repr__(agent)} session_id={session_id} tmux_name={tmux_name} note_id={note_id}")
    result = (
        (session_id and str(agent.get("session_id") or "") == session_id)
        or (tmux_name and str(agent.get("tmux_name") or "") == tmux_name)
        or (note_id and str(agent.get("note_id") or "") == note_id)
    )
    print(result)
    return result


def publish_task_rename(
    registry_entry: dict[str, Any],
    *,
    category: str = "",
    state_dir: Path | None = None,
) -> bool:
    """Push a renamed session's title and category into the taskbar payload at once.

    Mirrors :func:`publish_workflow_request`: instead of waiting for the next
    publisher tick, the existing owning row gets the new title and category
    color immediately, so the taskbar tile updates as soon as the rename
    command finishes.

    Parameters: registry_entry - updated session record; category - resolved
        category (empty when none); state_dir - optional tracker directory
        containing an existing taskbar payload.
    Returns: True when an existing owning display row was updated.
    """
    print(f"registry_entry={registry_entry} category={category} state_dir={state_dir}")
    target = payload_path(state_dir)
    if not target.exists():
        print(False)
        return False
    session_id = str(registry_entry.get("id") or "").strip()
    tmux_name = str(registry_entry.get("tmux_name") or "").strip()
    note_id = str(registry_entry.get("note_id") or "").strip()
    if not (session_id or tmux_name or note_id):
        print(False)
        return False
    kind = str(registry_entry.get("kind") or "").strip()
    title = agent_title(registry_entry, kind)
    normalized = str(category or "").strip().lower()
    color = TASK_COLORS.get(normalized)
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        changed = False
        for provider in payload.get("providers") or []:
            if not isinstance(provider, dict):
                continue
            for agent in provider.get("agents") or []:
                if not isinstance(agent, dict) or not _rename_row_matches(
                    agent, session_id, tmux_name, note_id
                ):
                    continue
                agent["title"] = title
                if color:
                    agent["category"] = normalized
                    agent["category_color"] = color
                changed = True
        if changed:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(changed)
    return changed


def read_model_status_payload(path: Path | None = None) -> dict[str, Any]:
    """Load the published payload, returning an empty document when missing."""
    target = path or payload_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("model status payload unreadable path=%s: %s", target, exc)
        return empty_payload()
    if not isinstance(raw, dict):
        return empty_payload()
    raw.setdefault("providers", [])
    raw.setdefault("harness_rates", [])
    raw.setdefault("codex_instance_count", 1)
    raw.setdefault("total_live", 0)
    raw.setdefault("total_running", 0)
    return raw


def registered_codex_instance_ids(state_dir: Path | None = None) -> frozenset[int]:
    """Read the Codex accounts without creating or changing the registry.

    Parameters: state_dir - optional tracker directory containing the registry.
    Returns: registered login ids, empty when the registry is unavailable.
    """
    print(f"state_dir={state_dir}")
    path = (state_dir or payload_path().parent) / REGISTRY_NAME
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("instances")
    except (OSError, ValueError, AttributeError):
        rows = None
    result = frozenset(
        int(row["id"]) for row in rows
        if isinstance(row, dict) and str(row.get("id") or "").isdecimal()
    ) if isinstance(rows, list) else frozenset()
    print(result)
    return result


def registered_codex_instance_count(state_dir: Path | None = None) -> int:
    """Count registered accounts for the taskbar CX color gradient.

    Parameters: state_dir - optional tracker directory containing the registry.
    Returns: the number of registered Codex logins, at least one.
    """
    print(f"state_dir={state_dir}")
    result = max(1, len(registered_codex_instance_ids(state_dir)))
    print(result)
    return result


def announcements_muted(state_dir: Path | None = None) -> bool:
    """Read the engine's effective mute setting for ACC's taskbar projection.

    Parameters: state_dir - shared ACC directory supplied to speech delegation.
    Returns: whether the TTS environment or persisted settings mute announcements.
    """
    print(f"state_dir={state_dir}")
    truthy = {"1", "true", "yes", "y", "on", "shutdown", "poweroff"}
    for name in ("ATTS_SILENT", "ACC_SILENT"):
        value = os.environ.get(name, "").strip()
        if value:
            result = value.lower() in truthy
            print(result)
            return result
    configured = os.environ.get("ATTS_STATE_DIR", "").strip()
    primary = Path(configured) if configured else (state_dir or payload_path().parent)
    legacy = Path.home() / ".local/state/codex-agent-tracker"
    for directory in (primary, legacy):
        try:
            value = (directory / "silent").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            result = value.lower() in truthy
            print(result)
            return result
    print(False)
    return False


@log_call(logger)
def publish_model_status(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    state_dir: Path | None = None,
    worktree_for: Callable[[str], str] | None = None,
    home: Path | None = None,
    harness_rates: list[dict[str, object]] | None = None,
) -> dict[str, Any]:
    """Build and write the dock indicator payload for one monitor tick.

    Parameters: entries - status rows for live agent terminals.
        registry_rows: ACC session registry rows.
        now: Reference clock.
        state_dir: Tracker state directory owning the payload file.
        worktree_for: Optional live pane-cwd probe (unused by the monitor tick).
        home: CLI history root for per-harness tok/s; defaults via
            :func:`acc_token_usage.resolve_usage_home`.
        harness_rates: Latest background rates; None retains synchronous collection.

    Returns: The payload document that was written.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} state_dir={state_dir} worktree_for={worktree_for} home={home} harness_rates={harness_rates}")
    registry_rows = list(registry_rows)
    reference = now or datetime.now(timezone.utc)
    rates = (build_published_harness_rates(home=home, now=reference, state_dir=state_dir)
             if harness_rates is None else harness_rates)
    payload = build_model_status_payload(
        entries,
        registry_rows,
        now=reference,
        worktree_for=worktree_for,
        harness_rates=rates,
        codex_instance_count=registered_codex_instance_count(state_dir),
    )
    payload["announcements_muted"] = announcements_muted(state_dir)
    write_model_status_payload(payload, path=payload_path(state_dir), registry_rows=registry_rows)
    print(payload)
    return payload


def render_plain(payload: dict[str, Any], *, now: datetime | None = None) -> str:
    """Render a published payload as human-readable console text.

    Live rows with a known run start show the compact ACC clock instead of the
    word ``RUNNING``. Footer counts still say ``N running / M live``.

    Args:
        payload: Document from :func:`build_model_status_payload`.
        now: Clock used to format live-run timers; defaults to UTC now.

    Returns:
        Multi-line text: one provider header per provider plus indented agent
        rows, or a single "no agents" line.
    """
    providers = payload.get("providers") or []
    lines: list[str] = []
    rate_bits: list[str] = []
    for row in active_harness_rates(payload.get("harness_rates") or []):
        value = row.get("tokens_per_second")
        label = str(row.get("label") or row.get("kind") or "?")
        per_min = row.get("tokens_per_minute")
        per_hour = row.get("tokens_per_hour")
        minute = "n/a" if per_min is None else format_compact_tokens(per_min)
        hour = "n/a" if per_hour is None else format_compact_tokens(per_hour)
        rate_bits.append(
            f"{label} {format_compact_tokens(value or 0)}/s {minute}/min {hour}/h"
        )
    if rate_bits:
        lines.append("Rates: " + "  ".join(rate_bits))
    if not providers:
        if not lines:
            return "No agent terminals are running."
        lines.append("No agent terminals are running.")
        return "\n".join(lines)
    for provider in providers:
        lines.append(
            f"{provider.get('label', '?')}: {provider.get('running', 0)} running "
            f"/ {provider.get('live', 0)} live"
        )
        for agent in provider.get("agents") or []:
            branch = agent.get("branch") or ""
            where = agent.get("worktree") or ""
            suffix = f" [{branch}]" if branch else ""
            project_tag = str(agent.get("project_tag") or "").strip()
            tag = f"{project_tag} " if project_tag else ""
            label = format_agent_phase_label(agent, now=now)
            lines.append(f"  {tag}{label:<12} {agent.get('title', '')}")
            if where:
                lines.append(f"               {where}{suffix}")
    return "\n".join(lines)
