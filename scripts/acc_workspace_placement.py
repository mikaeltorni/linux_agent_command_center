#!/usr/bin/env python3
"""Resolve Agent Command Center projects to Phrase Automation monitor settings.

Phrase Automation owns the project catalog and its per-workspace placement
settings. Agent Command Center reads that document without importing Phrase
Automation, keeping both repositories independently installable while making
raw CLI and restored-session terminal windows follow the same monitor choice.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call
from acc_model_status_bar import canonical_repo_path, resolve_workspace

logger = get_logger(__name__)

NOTES_FILE_ENV = "PHRASE_AUTOMATION_NOTES_FILE"
MONITOR_MIN = 1
MONITOR_MAX = 4
MONITOR_WINDOW_HOTKEYS_BUS = "org.gnome.shell.extensions.MonitorWindowHotkeys"
MONITOR_WINDOW_HOTKEYS_PATH = "/org/gnome/shell/extensions/monitor_window_hotkeys"
MONITOR_WINDOW_HOTKEYS_INTERFACE = "org.gnome.shell.extensions.MonitorWindowHotkeys"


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
        projects_root / "phrase_automation" / ".notes-session" / "notes.json",
    )
    for row in registry_rows:
        if not isinstance(row, dict):
            continue
        env = row.get("launch_env")
        if isinstance(env, dict):
            _add_candidate(candidates, seen, env.get(NOTES_FILE_ENV))
    return candidates


def _monitor_from_document(document: object, project_path: str) -> int | None:
    """Resolve a project monitor from one parsed Phrase Automation document."""
    if not isinstance(document, dict):
        return None
    mapping: dict[str, int] = {}
    for project in document.get("projects") or []:
        if not isinstance(project, dict):
            continue
        path = str(project.get("path") or "").strip().rstrip("/")
        workspace = project.get("workspace")
        if path and isinstance(workspace, int) and not isinstance(workspace, bool):
            mapping[path] = workspace
    workspace = resolve_workspace(project_path, mapping)
    if workspace is None:
        return None
    placements = document.get("workspace_placements")
    if not isinstance(placements, dict):
        return None
    placement = placements.get(str(workspace), placements.get(workspace))
    if not isinstance(placement, dict):
        return None
    monitor = placement.get("monitor")
    if (
        not isinstance(monitor, int)
        or isinstance(monitor, bool)
        or not MONITOR_MIN <= monitor <= MONITOR_MAX
    ):
        return None
    return monitor


@log_call(logger)
def resolve_project_monitor(
    project_path: str,
    *,
    launch_env: Mapping[str, str] | None = None,
    registry_rows: Iterable[dict[str, Any]] = (),
    notes_files: Sequence[Path] | None = None,
) -> int | None:
    """Return the configured 1-based monitor for an ACC project.

    Missing, stale, or malformed notes documents are skipped. This is a
    read-only compatibility boundary: no monitor assignment is guessed and no
    Phrase Automation state is changed.

    Args:
        project_path: Project checkout or linked worktree being launched.
        launch_env: Persisted launch metadata containing the exact notes file.
        registry_rows: Other ACC rows used to find legacy notes documents.
        notes_files: Explicit candidate override for tests.

    Returns:
        A monitor number from 1 through 4, or ``None`` when unconfigured.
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


@log_call(logger)
def place_terminal_process_on_monitor(
    pid: int,
    monitor: int,
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Move every visible X11 window owned by ``pid`` to ``monitor``.

    The existing MonitorWindowHotkeys extension owns monitor numbering and the
    actual Mutter move. ACC identifies the newly spawned terminal by PID,
    activates only that window, and invokes the extension's matching D-Bus
    method. Missing tools or a failed lookup soft-fail without disturbing any
    other window.

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor from Phrase Automation (1 through 4).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when at least one terminal window was moved successfully.
    """
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if (
        not isinstance(monitor, int)
        or isinstance(monitor, bool)
        or not MONITOR_MIN <= monitor <= MONITOR_MAX
    ):
        return False
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    gdbus = executable_lookup("gdbus")
    if not xdotool or not gdbus:
        logger.warning(
            "terminal monitor placement unavailable pid=%s monitor=%s xdotool=%s gdbus=%s",
            pid,
            monitor,
            bool(xdotool),
            bool(gdbus),
        )
        return False
    try:
        search = run(
            [
                xdotool,
                "search",
                "--sync",
                "--onlyvisible",
                "--pid",
                str(pid),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "terminal monitor window lookup failed pid=%s monitor=%s: %s",
            pid,
            monitor,
            exc,
        )
        return False
    if search.returncode != 0:
        logger.warning(
            "terminal monitor window lookup rejected pid=%s monitor=%s status=%s",
            pid,
            monitor,
            search.returncode,
        )
        return False
    window_ids = [line.strip() for line in (search.stdout or "").splitlines() if line.strip()]
    moved = 0
    method = f"{MONITOR_WINDOW_HOTKEYS_INTERFACE}.MoveToMonitor{monitor}"
    for window_id in window_ids:
        try:
            activated = run(
                [xdotool, "windowactivate", "--sync", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if activated.returncode != 0:
                continue
            placed = run(
                [
                    gdbus,
                    "call",
                    "--session",
                    "--dest",
                    MONITOR_WINDOW_HOTKEYS_BUS,
                    "--object-path",
                    MONITOR_WINDOW_HOTKEYS_PATH,
                    "--method",
                    method,
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning(
                "terminal monitor move failed pid=%s window=%s monitor=%s: %s",
                pid,
                window_id,
                monitor,
                exc,
            )
            continue
        if placed.returncode == 0:
            moved += 1
        else:
            logger.warning(
                "terminal monitor move rejected pid=%s window=%s monitor=%s status=%s",
                pid,
                window_id,
                monitor,
                placed.returncode,
            )
    if moved:
        logger.info(
            "terminal monitor placement complete pid=%s monitor=%s windows=%s",
            pid,
            monitor,
            moved,
        )
    return moved > 0


def schedule_terminal_monitor_placement(pid: int, monitor: int) -> None:
    """Place a newly spawned terminal off-thread after its X11 window maps.

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor.
    """

    def target() -> None:
        """Run the blocking PID-to-window lookup outside the launcher path."""
        place_terminal_process_on_monitor(pid, monitor)

    threading.Thread(
        target=target,
        name=f"acc-monitor-placement-{pid}",
        daemon=True,
    ).start()
    logger.info("terminal monitor placement scheduled pid=%s monitor=%s", pid, monitor)
