"""scripts/acc_workspace_placement.py — candidates slice.
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from acc_model_status_bar import canonical_repo_path, resolve_workspace




def _add_candidate(candidates: list[Path], seen: set[str], value: object) -> None:
    """Append one non-empty notes path once, preserving discovery priority."""
    text = str(value or "").strip()
    if not text:
        return
    path = Path(text).expanduser()
    key = str(path)
    if key in seen:
        return
    seen.add(key)
    candidates.append(path)


def _projects_root_for(path: str) -> Path:
    """Return the projects-family root owning a checkout or linked worktree."""
    canonical = Path(canonical_repo_path(path) or path).expanduser()
    parent = canonical.parent
    if parent.name == "projects":
        return parent
    return Path.home() / "projects"


def candidate_notes_files(
    project_path: str,
    *,
    launch_env: Mapping[str, str] | None = None,
    registry_rows: Iterable[dict[str, Any]] = (),
) -> list[Path]:
    """Return Phrase Automation notes documents in placement lookup order.

    Args:
        project_path: Project checkout or linked worktree being launched.
        launch_env: Persisted session environment. Its exact notes link wins.
        registry_rows: Other ACC rows used only as a compatibility fallback.

    Returns:
        Deduplicated paths ordered from session-specific to canonical and then
        legacy registry-derived candidates.
    """
    candidates: list[Path] = []
    seen: set[str] = set()
    _add_candidate(candidates, seen, (launch_env or {}).get(NOTES_FILE_ENV))
    _add_candidate(candidates, seen, os.environ.get(NOTES_FILE_ENV))
    projects_root = _projects_root_for(project_path)
    _add_candidate(
        candidates,
        seen,
        projects_root / "linux_keyboard_workflows" / ".notes-session" / "notes.json",
    )
    _add_candidate(
        candidates,
        seen,
        projects_root / "phrase_automation" / ".notes-session" / "notes.json",
    )
    for row in registry_rows:
        if not isinstance(row, dict):
            continue
        env = row.get("launch_env")
        if isinstance(env, dict):
            _add_candidate(candidates, seen, env.get(NOTES_FILE_ENV))
    return candidates


@dataclass(frozen=True)
class ProjectPlacement:
    """Desktop placement a Phrase Automation project asks a window to take.

    Attributes:
        workspace: 1-based desktop workspace owning the project, or ``None``
            when the project carries no workspace tag.
        monitor: 1-based monitor pinned to that workspace, or ``None`` when the
            workspace has no monitor row.
        tile: Half-screen tile mode (``right``/``left``/``top``/``bottom``)
            pinned to that workspace, or ``None`` when untiled.
    """

    workspace: int | None = None
    monitor: int | None = None
    tile: str | None = None

    def __bool__(self) -> bool:
        """Return whether this placement asks for any window move at all."""
        return (
            self.workspace is not None
            or self.monitor is not None
            or self.tile is not None
        )
