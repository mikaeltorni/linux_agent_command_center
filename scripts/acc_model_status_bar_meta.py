"""scripts/acc_model_status_bar.py — meta slice.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Iterable
from tracker_project_context import window_title_description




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
