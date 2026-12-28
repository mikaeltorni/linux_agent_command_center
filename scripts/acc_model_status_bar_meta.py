"""scripts/acc_model_status_bar.py — meta slice.
"""
from __future__ import annotations

import sys
import json
import os
from pathlib import Path
from typing import Any, Callable, Iterable
from tracker_project_context import window_title_description




def provider_meta(kind: str) -> dict[str, str]:
    """Return icon/label metadata for an agent kind.
    Parameters: kind - agent kind.
    Returns: provider metadata.
    """
    print(f"kind={kind}", file=sys.stderr)
    key = (kind or "").strip().lower()
    known = _PROVIDER_BY_KIND.get(key)
    if known:
        print("result=<private metadata>", file=sys.stderr)
        return dict(known)
    print("result=<private metadata>", file=sys.stderr)
    return {"kind": key or "unknown", "label": (key or "unknown").title(), "icon": _UNKNOWN_ICON}


def payload_path(state_dir: Path | None = None) -> Path:
    """Return the published model-status-bar document path.
    Parameters: state_dir - tracker state directory.
    Returns: published document path.
    """
    print(f"state_dir=<private>", file=sys.stderr)
    from agent_status_publisher import default_state_dir

    print("result=<private metadata>", file=sys.stderr)
    return (state_dir or default_state_dir()) / PAYLOAD_FILENAME


def git_branch(worktree: str) -> str:
    """Return the checked-out branch for a worktree path without running git.
    Parameters: worktree - checkout path.
    Returns: branch, detached hash or empty text.
    """
    print(f"worktree=<private>", file=sys.stderr)
    path = (worktree or "").strip()
    if not path:
        print("result=<private metadata>", file=sys.stderr)
        return ""
    try:
        git_path = Path(path) / ".git"
        if git_path.is_file():
            pointer = git_path.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                print("result=<private metadata>", file=sys.stderr)
                return ""
            git_dir = Path(pointer.split(":", 1)[1].strip())
            if not git_dir.is_absolute():
                git_dir = (Path(path) / git_dir).resolve()
        elif git_path.is_dir():
            git_dir = git_path
        else:
            print("result=<private metadata>", file=sys.stderr)
            return ""
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.debug("git branch read failed worktree=%s: %s", path, exc)
        print("result=<private metadata>", file=sys.stderr)
        return ""
    if head.startswith("ref:"):
        print("result=<private metadata>", file=sys.stderr)
        return head.split("/", 2)[-1].strip()
    print("result=<private metadata>", file=sys.stderr)
    return head[:10]


def _project_maps(notes_file: str) -> tuple[dict[str, int], dict[str, str]]:
    """Cache effective workspace and tag maps from the shared project catalog.
    Parameters: notes_file - legacy document path.
    Returns: workspace and tag maps.
    """
    print(f"notes_file=<private>", file=sys.stderr)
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
        print("result=<private metadata>", file=sys.stderr)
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
    print("result=<private metadata>", file=sys.stderr)
    return result


def _workspace_map(notes_file: str) -> dict[str, int]:
    """Return the cached ``project path → workspace`` compatibility view.
    Parameters: notes_file - legacy document path.
    Returns: workspace assignments.
    """
    print(f"notes_file=<private>", file=sys.stderr)
    print("result=<private metadata>", file=sys.stderr)
    return _project_maps(notes_file)[0]


def canonical_repo_path(path: str) -> str:
    """Map a linked worktree path back to its canonical repository checkout.
    Parameters: path - checkout path.
    Returns: canonical checkout path.
    """
    print(f"path=<private>", file=sys.stderr)
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned:
        print("result=<private metadata>", file=sys.stderr)
        return ""
    parts = Path(cleaned).parts
    if WORKTREE_STORE_DIR not in parts:
        print("result=<private metadata>", file=sys.stderr)
        return cleaned
    index = parts.index(WORKTREE_STORE_DIR)
    if index + 1 >= len(parts):
        print("result=<private metadata>", file=sys.stderr)
        return cleaned
    repo = parts[index + 1].split(WORKTREE_NAME_SEPARATOR, 1)[0]
    if not repo:
        print("result=<private metadata>", file=sys.stderr)
        return cleaned
    print("result=<private metadata>", file=sys.stderr)
    return str(Path(*parts[:index], repo))


def resolve_workspace(path: str, mapping: dict[str, int]) -> int | None:
    """Return the workspace number owning a repository or worktree path.
    Parameters: path - checkout path; mapping - project metadata.
    Returns: workspace number or None.
    """
    print(f"path=<private> mapping=<private>", file=sys.stderr)
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned or not mapping:
        print("result=<private metadata>", file=sys.stderr)
        return None
    for candidate in (cleaned, canonical_repo_path(cleaned)):
        if not candidate:
            continue
        current = Path(candidate)
        for ancestor in (current, *current.parents):
            workspace = mapping.get(str(ancestor))
            if workspace is not None:
                print("result=<private metadata>", file=sys.stderr)
                return workspace
    print("result=<private metadata>", file=sys.stderr)
    return None


def resolve_project_tag(path: str, mapping: dict[str, str]) -> str:
    """Return the Phrase Automation label owning a repo or worktree path.
    Parameters: path - checkout path; mapping - project metadata.
    Returns: project label or empty text.
    """
    print(f"path=<private> mapping=<private>", file=sys.stderr)
    cleaned = (path or "").strip().rstrip("/")
    if not cleaned or not mapping:
        print("result=<private metadata>", file=sys.stderr)
        return ""
    for candidate in (cleaned, canonical_repo_path(cleaned)):
        if not candidate:
            continue
        current = Path(candidate)
        for ancestor in (current, *current.parents):
            tag = mapping.get(str(ancestor))
            if tag:
                print("result=<private metadata>", file=sys.stderr)
                return tag
    print("result=<private metadata>", file=sys.stderr)
    return ""


def project_maps_for_registry(
    registry_rows: Iterable[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, str]]:
    """Merge project workspace/tag maps from every notes document in use.
    Parameters: registry_rows - session records.
    Returns: combined workspace and tag maps.
    """
    print(f"registry_rows=<private>", file=sys.stderr)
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
    print("result=<private metadata>", file=sys.stderr)
    return merged_workspaces, merged_tags


def workspace_map_for_registry(registry_rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Return the compatibility workspace-only view of the merged catalog.
    Parameters: registry_rows - session records.
    Returns: combined workspace assignments.
    """
    print(f"registry_rows=<private>", file=sys.stderr)
    print("result=<private metadata>", file=sys.stderr)
    return project_maps_for_registry(registry_rows)[0]


def _row_as_dict(entry: Any) -> dict[str, Any]:
    """Normalize an AgentStatusEntry or snapshot row into a plain dict.
    Parameters: entry - published agent.
    Returns: plain row data.
    """
    print(f"entry=<private>", file=sys.stderr)
    if isinstance(entry, dict):
        print("result=<private metadata>", file=sys.stderr)
        return dict(entry)
    as_dict = getattr(entry, "as_dict", None)
    if callable(as_dict):
        print("result=<private metadata>", file=sys.stderr)
        return dict(as_dict())
    print("result=<private metadata>", file=sys.stderr)
    return {}


def _registry_by_tmux(registry_rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index session registry rows by their tmux session name.
    Parameters: registry_rows - session records.
    Returns: sessions indexed by name.
    """
    print(f"registry_rows=<private>", file=sys.stderr)
    indexed: dict[str, dict[str, Any]] = {}
    for row in registry_rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("tmux_name") or "").strip()
        if name:
            indexed[name] = row
    print("result=<private metadata>", file=sys.stderr)
    return indexed


def _clean_title(text: str) -> str:
    """Collapse whitespace and clip a title to the menu-safe length.
    Parameters: text - display text.
    Returns: single clipped line.
    """
    print(f"text=<private>", file=sys.stderr)
    collapsed = " ".join((text or "").split())
    if len(collapsed) > MAX_TITLE_CHARS:
        print("result=<private metadata>", file=sys.stderr)
        return collapsed[: MAX_TITLE_CHARS - 1].rstrip() + "…"
    print("result=<private metadata>", file=sys.stderr)
    return collapsed


def agent_title(registry_entry: dict[str, Any], kind: str) -> str:
    """Return the human-facing title for one agent row.
    Parameters: registry_entry - session record; kind - agent kind.
    Returns: shared description or fallback identity.
    """
    print(f"registry_entry=<private> kind={kind}", file=sys.stderr)
    entry = registry_entry or {}
    summary = str(entry.get("summary") or "").strip()
    if summary and summary != f"({kind})":
        result = window_title_description(summary)
        print("result=<private metadata>", file=sys.stderr)
        return result
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    label = _clean_title(str(env.get("ACC_LABEL") or ""))
    if label:
        print("result=<private metadata>", file=sys.stderr)
        return label
    project = _clean_title(str(entry.get("project_name") or ""))
    if project:
        print("result=<private metadata>", file=sys.stderr)
        return project
    result = f"({kind or 'agent'})"
    print("result=<private metadata>", file=sys.stderr)
    return result
