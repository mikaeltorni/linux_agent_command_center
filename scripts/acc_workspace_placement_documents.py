"""scripts/acc_workspace_placement.py — documents slice.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call
from acc_model_status_bar import canonical_repo_path, resolve_workspace




def _normalized_tile(value: object) -> str | None:
    """Return a supported half-screen tile mode, or ``None`` when unusable."""
    if not isinstance(value, str):
        return None
    resolved = value.strip().lower()
    return resolved if resolved in TILE_MODES else None


def _workspace_from_document(document: Mapping[str, Any], project_path: str) -> int | None:
    """Resolve the workspace tagged on the project owning ``project_path``."""
    mapping: dict[str, int] = {}
    for project in document.get("projects") or []:
        if not isinstance(project, dict):
            continue
        path = str(project.get("path") or "").strip().rstrip("/")
        workspace = _normalized_workspace(project.get("workspace"))
        if path and workspace is not None:
            mapping[path] = workspace
    return resolve_workspace(project_path, mapping)


def _placement_from_document(document: object, project_path: str) -> ProjectPlacement:
    """Resolve workspace and monitor from one parsed Phrase Automation document.

    Args:
        document: Parsed notes JSON, or any non-mapping value to ignore.
        project_path: Project checkout or linked worktree being placed.

    Returns:
        The project's placement; falsy when the document does not claim the
        path or the claimed workspace number is out of range.
    """
    if not isinstance(document, dict):
        return ProjectPlacement()
    workspace = _workspace_from_document(document, project_path)
    if workspace is None:
        return ProjectPlacement()
    placements = document.get("workspace_placements")
    placement = None
    if isinstance(placements, dict):
        placement = placements.get(str(workspace), placements.get(workspace))
    if not isinstance(placement, dict):
        placement = {}
    return ProjectPlacement(
        workspace=workspace,
        monitor=_normalized_monitor(placement.get("monitor")),
        tile=_normalized_tile(placement.get("tile")),
    )


def _monitor_from_document(document: object, project_path: str) -> int | None:
    """Resolve a project monitor from one parsed Phrase Automation document."""
    return _placement_from_document(document, project_path).monitor


@log_call(logger)
def _iter_placement_documents(
    project_path: str,
    *,
    launch_env: Mapping[str, str] | None = None,
    registry_rows: Iterable[dict[str, Any]] = (),
    notes_files: Sequence[Path] | None = None,
):
    """Yield ``(path, parsed document)`` for each readable notes candidate.

    Missing, stale, or malformed documents are skipped with a debug log: this
    is a read-only compatibility boundary that never guesses or writes Phrase
    Automation state.

    Args:
        project_path: Project checkout or linked worktree being launched.
        launch_env: Persisted launch metadata containing the exact notes file.
        registry_rows: Other ACC rows used to find legacy notes documents.
        notes_files: Explicit candidate override for tests.

    Yields:
        Tuples of the candidate path and its parsed JSON document.
    """
    candidates = list(notes_files) if notes_files is not None else candidate_notes_files(
        project_path,
        launch_env=launch_env,
        registry_rows=registry_rows,
    )
    for path in candidates:
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.debug("workspace placement document skipped path=%s: %s", path, exc)
            continue
        yield path, document
