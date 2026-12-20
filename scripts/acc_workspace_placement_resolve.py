"""scripts/acc_workspace_placement.py — resolve slice.
"""
from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Callable




def resolve_project_placement(
    project_path: str,
    *,
    launch_env: Mapping[str, str] | None = None,
    registry_rows: Iterable[dict[str, Any]] = (),
    notes_files: Sequence[Path] | None = None,
) -> ProjectPlacement:
    """Resolve explicit project placement before the configured fallback.

    Parameters: project_path - project or worktree path; launch_env - saved notes linkage; registry_rows - legacy notes links; notes_files - explicit candidate paths.
    Returns: the workspace, monitor, and tile requested for the window.
    """
    print(f"project_path={project_path} launch_env={ {key: '<redacted>' if any(marker in key.upper() for marker in ('KEY', 'TOKEN', 'SECRET', 'PASSWORD')) else value for key, value in (launch_env or {}).items()} } registry_rows={object.__repr__(registry_rows)} notes_files={notes_files}", file=sys.stderr)
    from acc_project_registry import default_workspace, project_rows, repository_root

    if Path(project_path).is_dir():
        try:
            project_path = str(repository_root(project_path))
        except (OSError, ValueError):
            pass

    placement_env = {NOTES_FILE_ENV: (launch_env or {}).get(NOTES_FILE_ENV, "")}
    placement_rows = [
        {"launch_env": {NOTES_FILE_ENV: row.get("launch_env", {}).get(NOTES_FILE_ENV, "")}}
        for row in registry_rows if isinstance(row, dict) and isinstance(row.get("launch_env"), dict)
    ]
    documents = list(_iter_placement_documents(
        project_path, launch_env=placement_env, registry_rows=placement_rows, notes_files=notes_files,
    ))
    if not documents:
        documents = [(None, {"projects": []})]
    for path, document in documents:
        if isinstance(document, dict):
            document = {**document, "projects": project_rows(document.get("projects", []))}
        placement = _placement_from_document(document, project_path)
        if placement:
            print(placement, file=sys.stderr)
            return placement
    try:
        workspace = default_workspace()
    except (OSError, ValueError):
        workspace = None
    placement = ProjectPlacement(workspace=workspace)
    if workspace is not None:
        for path, document in documents:
            configured = document.get("workspace_placements", {}) if isinstance(document, dict) else {}
            value = configured.get(str(workspace), {}) if isinstance(configured, dict) else {}
            if isinstance(value, dict) and value:
                placement = ProjectPlacement(workspace, _normalized_monitor(value.get("monitor")), _normalized_tile(value.get("tile")))
                break
    print(placement, file=sys.stderr)
    return placement


def resolve_project_monitor(
    project_path: str,
    *,
    launch_env: Mapping[str, str] | None = None,
    registry_rows: Iterable[dict[str, Any]] = (),
    notes_files: Sequence[Path] | None = None,
) -> int | None:
    """Return the configured 1-based monitor for an ACC project.

    Compatibility surface kept for callers that only care about the monitor;
    :func:`resolve_project_placement` is the full placement contract.

    Args:
        project_path: Project checkout or linked worktree being launched.
        launch_env: Persisted launch metadata containing the exact notes file.
        registry_rows: Other ACC rows used to find legacy notes documents.
        notes_files: Explicit candidate override for tests.

    Returns:
        A monitor number from 1 through 6, or ``None`` when unconfigured.
    """
    for path, document in _iter_placement_documents(
        project_path,
        launch_env=launch_env,
        registry_rows=registry_rows,
        notes_files=notes_files,
    ):
        monitor = _monitor_from_document(document, project_path)
        if monitor is None:
            continue
        logger.info(
            "workspace monitor resolved project=%s monitor=%s notes=%s",
            project_path,
            monitor,
            path,
        )
        return monitor
    logger.debug("workspace monitor unassigned project=%s", project_path)
    return None
