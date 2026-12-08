#!/usr/bin/env python3
"""Resolve Agent Command Center projects to Phrase Automation placement settings.

Phrase Automation owns the project catalog and its per-workspace placement
settings. Agent Command Center reads that document without importing Phrase
Automation, keeping both repositories independently installable while making
raw CLI and restored-session terminal windows follow the same desktop
workspace and monitor choice.

A project tag carries a 1-based ``workspace``; the ``workspace_placements``
map optionally pins that workspace to a monitor. Placement therefore always
applies the workspace move first (the window belongs to that desktop even when
no monitor is pinned) and only then hands the window to the
MonitorWindowHotkeys extension, mirroring Phrase Automation's own
``run_terminal_placement`` order.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call
from acc_model_status_bar import canonical_repo_path, resolve_workspace

# The module doubles as the detached placement runner, where ``__name__`` is
# ``"__main__"``. A fixed logger name keeps every record for this component in
# one ``.log/acc_workspace_placement.log`` file instead of splitting the
# runner's results into a stray ``__main__.log``.
LOGGER_NAME = "acc_workspace_placement"
logger = get_logger(LOGGER_NAME)

NOTES_FILE_ENV = "PHRASE_AUTOMATION_NOTES_FILE"
MONITOR_MIN = 1
MONITOR_MAX = 6
WORKSPACE_MIN = 1
WORKSPACE_MAX = 10
TILE_MODES = ("right", "left", "top", "bottom")
_TILE_HALF_METHODS = {
    "right": "TileRightHalf",
    "left": "TileLeftHalf",
    "top": "TileTopHalf",
    "bottom": "TileBottomHalf",
}
MONITOR_WINDOW_HOTKEYS_BUS = "org.gnome.shell.extensions.MonitorWindowHotkeys"
MONITOR_WINDOW_HOTKEYS_PATH = "/org/gnome/shell/extensions/monitor_window_hotkeys"
MONITOR_WINDOW_HOTKEYS_INTERFACE = "org.gnome.shell.extensions.MonitorWindowHotkeys"
AUTOMATIC_TILING_BUS = "org.gnome.shell.extensions.AutomaticWindowTiling"
AUTOMATIC_TILING_PATH = "/org/gnome/shell/extensions/automatic_window_tiling"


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


def _normalized_workspace(value: object) -> int | None:
    """Return a valid 1-based workspace number, or ``None`` when unusable."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if not WORKSPACE_MIN <= value <= WORKSPACE_MAX:
        return None
    return value


def _normalized_monitor(value: object) -> int | None:
    """Return a valid 1-based monitor number, or ``None`` when unusable."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if not MONITOR_MIN <= value <= MONITOR_MAX:
        return None
    return value


def _primary_monitor_from_display_config(payload: str) -> int | None:
    """Parse GNOME's logical monitor order and find its primary display.

    Parameters: payload - Mutter GetCurrentState output in GVariant text format.
    Returns: the 1-based primary monitor number, or None when unresolvable.
    """
    print(f"payload={payload}")
    # Mode tuples start with a quoted mode id; only logical monitor tuples
    # have x, y, scale, transform and a primary flag before connector specs.
    flags = re.findall(
        r"\(-?\d+,\s*-?\d+,\s*[\d.]+,\s*(?:uint32\s+)?\d+,\s*(true|false),\s*\[\('",
        payload,
    )
    result = next((index + 1 for index, flag in enumerate(flags) if flag == "true"), None)
    result = _normalized_monitor(result)
    print(result)
    return result


def default_placement_monitor(
    configured: int | None,
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int | None:
    """Use a configured launch monitor or GNOME's primary display.

    Parameters: configured - validated optional workspace monitor; which - injectable
        executable lookup; run - injectable subprocess runner.
    Returns: the configured or primary 1-based monitor, or None when unknown.
    """
    print(f"configured={configured} which={which} run={run}")
    if configured is not None:
        print(configured)
        return configured
    gdbus = (which or shutil.which)("gdbus")
    if not gdbus:
        print(None)
        return None
    try:
        state = (run or subprocess.run)(
            [gdbus, "call", "--session", "--dest", "org.gnome.Mutter.DisplayConfig",
             "--object-path", "/org/gnome/Mutter/DisplayConfig", "--method",
             "org.gnome.Mutter.DisplayConfig.GetCurrentState"],
            check=False, capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        print(None)
        return None
    result = _primary_monitor_from_display_config(state.stdout or "") if state.returncode == 0 else None
    print(result)
    return result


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


def _window_ids_for_pid(
    pid: int,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    wait: bool = True,
    include_minimized: bool = False,
) -> list[str]:
    """Find X11 windows owned by a spawned terminal.

    Parameters: pid - terminal process id; xdotool - executable path;
        run - command runner; wait - let xdotool wait for a match;
        include_minimized - allow windows that start minimized.
    Returns: Window ids as strings, or an empty list without a match.
    """
    print(f"pid={pid} xdotool={xdotool} run={run} wait={wait} include_minimized={include_minimized}")
    flags = ["--sync"] if wait else []
    if not include_minimized:
        flags.append("--onlyvisible")
    try:
        search = run(
            [xdotool, "search", *flags, "--pid", str(pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20 if wait else 2,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("terminal window lookup failed pid=%s: %s", pid, exc)
        print([])
        return []
    if search.returncode != 0:
        if wait:
            logger.warning(
                "terminal window lookup rejected pid=%s status=%s", pid, search.returncode
            )
        print([])
        return []
    window_ids = [line.strip() for line in (search.stdout or "").splitlines() if line.strip()]
    print(window_ids)
    return window_ids


def _window_desktop(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> int | None:
    """Return the 0-based X11 desktop currently holding one window.

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        The desktop index, or ``None`` when it could not be read (an unmapped
        transient window has no ``_NET_WM_DESKTOP`` property yet).
    """
    try:
        result = run(
            [xdotool, "get_desktop_for_window", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window desktop read failed window=%s: %s", window_id, exc)
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None


def _move_window_to_workspace(
    window_id: str,
    workspace: int,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Send one window to a 1-based workspace and confirm it landed there.

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        workspace: 1-based Phrase Automation workspace number.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when the window reports the target 0-based desktop afterwards.
    """
    target = workspace - 1
    try:
        moved = run(
            [xdotool, "set_desktop_for_window", window_id, str(target)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "terminal workspace move failed window=%s workspace=%s: %s",
            window_id,
            workspace,
            exc,
        )
        return False
    if moved.returncode != 0:
        logger.warning(
            "terminal workspace move rejected window=%s workspace=%s status=%s",
            window_id,
            workspace,
            moved.returncode,
        )
        return False
    return _window_desktop(window_id, xdotool=xdotool, run=run) == target


def _settle_windows_on_workspace(
    lookup: Callable[[], list[str]],
    workspace: int,
    *,
    target: str,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> tuple[list[str], bool]:
    """Move every window ``lookup`` reports to ``workspace`` until it is stable.

    Kitty can expose a short-lived transient window before its real window
    maps, so a single search-and-move races the window manager and may relocate
    only the transient. This mirrors Phrase Automation's ``place_window_in_
    workspace``: re-run the lookup, move and verify every window found, and
    succeed only once two consecutive rounds return the same verified set. An
    in-place launch passes a lookup returning its own already-mapped window, so
    the same verify-and-retry loop covers a move the window manager rejects
    while the desktop is busy.

    Args:
        lookup: Callable returning the current target window ids.
        workspace: 1-based target workspace.
        target: Human-readable target description used in logs.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between rescans.
        attempts: Maximum rescan rounds before giving up.
        delay: Seconds waited between rescan rounds.

    Returns:
        A ``(window_ids, verified)`` pair. ``verified`` is ``False`` when the
        loop exhausted ``attempts`` without a stable, confirmed window set.
    """
    previous_verified: list[str] | None = None
    window_ids: list[str] = []
    for attempt in range(attempts):
        if attempt:
            sleep(delay)
        window_ids = lookup()
        verified = bool(window_ids) and all(
            _move_window_to_workspace(
                window_id, workspace, xdotool=xdotool, run=run
            )
            for window_id in window_ids
        )
        if verified and window_ids == previous_verified:
            return window_ids, True
        previous_verified = window_ids if verified else None
    if window_ids:
        logger.warning(
            "terminal workspace placement unverified %s workspace=%s windows=%s",
            target,
            workspace,
            window_ids,
        )
    return window_ids, False


def call_window_hotkey_method(
    window_id: str,
    method_name: str,
    *,
    xdotool: str,
    gdbus: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    background: bool = False,
) -> bool:
    """Invoke a MonitorWindowHotkeys action on one explicit window.

    Background placement targets the XID directly and never activates a window.
    Interactive consumers retain the focused-window action by default. Method
    names are the same ones the Ctrl+Back tiler and Phrase Automation use (``MoveToMonitor1``-``6``,
    ``TileLeftHalf`` and friends).

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        method_name: Bare extension method name, without its interface prefix.
        xdotool: Resolved ``xdotool`` executable path.
        gdbus: Resolved ``gdbus`` executable path.
        run: Injectable subprocess runner.
        background: Preserve focus and the active workspace when true.

    Returns:
        ``True`` when the extension reported a successful call.
    """
    action = "PerformWindowAction" if background else method_name
    method = f"{MONITOR_WINDOW_HOTKEYS_INTERFACE}.{action}"
    try:
        if not background:
            activated = run(
                [xdotool, "windowactivate", "--sync", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if activated.returncode != 0:
                return False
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
                *([window_id, method_name] if background else []),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "terminal window hotkey call failed window=%s method=%s: %s",
            window_id,
            method_name,
            exc,
        )
        return False
    if placed.returncode != 0:
        logger.warning(
            "terminal window hotkey call rejected window=%s method=%s status=%s",
            window_id,
            method_name,
            placed.returncode,
        )
        return False
    return True


# Compatibility alias: this helper was module-private until other ACC window
# tooling needed the same extension call. Kept so existing references resolve.
_call_window_hotkey_method = call_window_hotkey_method


def tile_half_method(tile: str) -> str:
    """Return the MonitorWindowHotkeys method that half-tiles a window.

    Args:
        tile: Tile mode from :data:`TILE_MODES` (``left``/``right``/``top``/
            ``bottom``).

    Returns:
        The bare extension method name, or "" when ``tile`` is unsupported.
    """
    return _TILE_HALF_METHODS.get(_normalized_tile(tile) or "", "")


@log_call(logger)
def tile_window_group(
    window_id: str,
    *,
    gdbus: str,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Apply the Super+T grid on an X11 window's workspace without focus changes."""
    if not window_id or not gdbus:
        logger.warning("automatic tiling unavailable window=%s gdbus=%s", window_id, bool(gdbus))
        return False
    try:
        result = run(
            [gdbus, "call", "--session", "--dest", AUTOMATIC_TILING_BUS,
             "--object-path", AUTOMATIC_TILING_PATH, "--method",
             f"{AUTOMATIC_TILING_BUS}.TileWindowGroup", window_id],
            check=False, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("automatic tiling failed window=%s: %s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning("automatic tiling rejected window=%s status=%s", window_id, result.returncode)
        return False
    logger.info("automatic tiling complete window=%s", window_id)
    return True


@log_call(logger)
def _place_windows(
    lookup: Callable[[str, Callable[..., subprocess.CompletedProcess[str]]], list[str]],
    *,
    target: str,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    auto_grid: bool = False,
    ready_windows: list[str] | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place the windows ``lookup`` reports on their project desktop.

    Shared core behind :func:`place_terminal_process` (spawned launches, found
    by pid) and :func:`place_terminal_window` (in-place launches, which already
    know their own window). The workspace move runs first and the monitor move
    second, matching Phrase Automation's ``run_terminal_placement`` so a raw
    command-line launch lands exactly where a Notes-originated launch would.
    Missing tools or a failed lookup soft-fail without disturbing any other
    window.

    Parameters: lookup: Callable receiving ``(xdotool, run)`` and returning window ids.
        target: Human-readable target description used in logs.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        auto_grid: Retile the new window's application group after placement.
        ready_windows: Optional collector for windows that completed placement.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace rescans.
        attempts: Maximum workspace rescan rounds before giving up.
        delay: Seconds waited between workspace rescan rounds.

    Returns: True when at least one window was placed successfully.
    """
    print(f"lookup={lookup} target={target} workspace={workspace} monitor={monitor} tile={tile} "
          f"auto_grid={auto_grid} ready_windows={ready_windows} which={which} run={run} "
          f"sleep={sleep} attempts={attempts} delay={delay}")
    workspace = _normalized_workspace(workspace)
    monitor = _normalized_monitor(monitor)
    tile = _normalized_tile(tile)
    hotkey_methods: list[str] = []
    if monitor is not None:
        hotkey_methods.append(f"MoveToMonitor{monitor}")
    if tile is not None:
        hotkey_methods.append(_TILE_HALF_METHODS[tile])
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    gdbus = executable_lookup("gdbus")
    if not xdotool or (hotkey_methods and not gdbus):
        logger.warning(
            "terminal placement unavailable %s workspace=%s monitor=%s "
            "tile=%s xdotool=%s gdbus=%s",
            target,
            workspace,
            monitor,
            tile,
            bool(xdotool),
            bool(gdbus),
        )
        print(False)
        return False
    if workspace is not None:
        # Settling the workspace first also gives the real Kitty window time to
        # map, so the monitor and tile hotkeys act on it rather than on a
        # transient placeholder.
        window_ids, workspace_verified = _settle_windows_on_workspace(
            lambda: lookup(xdotool, run),
            workspace,
            target=target,
            xdotool=xdotool,
            run=run,
            sleep=sleep,
            attempts=attempts,
            delay=delay,
        )
    else:
        window_ids = []
        for attempt in range(attempts):
            window_ids = lookup(xdotool, run)
            if window_ids:
                break
            if attempt + 1 < attempts:
                sleep(delay)
        workspace_verified = False
    placed = 0
    for window_id in window_ids:
        moved = workspace_verified
        actions_succeeded = True
        for method_name in hotkey_methods:
            succeeded = _call_window_hotkey_method(
                window_id,
                method_name,
                xdotool=xdotool,
                gdbus=gdbus,
                run=run,
                background=True,
            )
            actions_succeeded = actions_succeeded and succeeded
            moved = moved or succeeded
        if ready_windows is not None and (workspace is None or workspace_verified) and actions_succeeded:
            ready_windows.append(window_id)
        if auto_grid and (workspace is None or workspace_verified):
            moved = tile_window_group(window_id, gdbus=gdbus, run=run) or moved
        if moved:
            placed += 1
    if placed:
        logger.info(
            "terminal placement complete %s workspace=%s monitor=%s tile=%s "
            "windows=%s",
            target,
            workspace,
            monitor,
            tile,
            placed,
        )
    result = placed > 0
    print(result)
    return result


def place_terminal_window(
    window_id: str,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place one already-mapped X11 window on its project desktop.

    Used by in-place command-line launches, which attach the agent inside the
    terminal the user typed in: there is no spawned pid to search for, and the
    launching window is known exactly from ``WINDOWID``. Targeting the window
    id rather than the emulator pid also protects desktops where one terminal
    process owns several OS windows — only the launching window is moved.

    Args:
        window_id: X11 window id of the terminal running the launch.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace retries.
        attempts: Maximum workspace retry rounds before giving up.
        delay: Seconds waited between workspace retry rounds.

    Returns:
        ``True`` when the window was placed successfully.
    """
    window_id = (window_id or "").strip()
    if not window_id:
        logger.debug("terminal placement skipped: no window id for in-place launch")
        return False
    return _place_windows(
        lambda _xdotool, _run: [window_id],
        target=f"window={window_id}",
        workspace=workspace,
        monitor=monitor,
        tile=tile,
        which=which,
        run=run,
        sleep=sleep,
        attempts=attempts,
        delay=delay,
    )


def current_window_id(
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return the X11 window id of the terminal this process is running in.

    ``WINDOWID`` is exported by Kitty and most X11 emulators and is the exact,
    race-free answer. Emulators that do not export it fall back to the focused
    window, which is the launching terminal at the moment a command-line agent
    launch runs.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The window id, or ``""`` when no window could be identified.
    """
    window_id = (os.environ.get("WINDOWID") or "").strip()
    if window_id:
        return window_id
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    if not xdotool:
        logger.debug("current window lookup skipped: xdotool unavailable")
        return ""
    try:
        active = run(
            [xdotool, "getactivewindow"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("current window lookup failed: %s", exc)
        return ""
    if active.returncode != 0:
        logger.warning("current window lookup rejected status=%s", active.returncode)
        return ""
    return (active.stdout or "").strip()


def read_window_wm_class(
    window_id: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return the X11 ``WM_CLASS`` class string for ``window_id``.

    GNOME matches desktop icons against the class (second) field. Failures
    return empty so callers treat the window as unbranded rather than
    guessing a provider.
    """
    wid = str(window_id or "").strip()
    if not wid:
        return ""
    try:
        result = run(
            ["xprop", "-id", wid, "WM_CLASS"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("WM_CLASS lookup failed window=%s: %s", wid, exc)
        return ""
    if result.returncode != 0:
        logger.debug(
            "WM_CLASS lookup rejected window=%s status=%s",
            wid,
            result.returncode,
        )
        return ""
    quoted = re.findall(r'"([^"]*)"', result.stdout or "")
    if not quoted:
        return ""
    return quoted[-1]


def current_window_wm_class(
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return ``WM_CLASS`` for the terminal this process is running in."""
    return read_window_wm_class(current_window_id(which=which, run=run), run=run)


def place_terminal_process(
    pid: int,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    ready_windows: list[str] | None = None,
    include_minimized: bool = False,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place the X11 windows owned by ``pid`` on its project desktop.

    The workspace move runs first and the monitor move second, matching Phrase
    Automation's ``run_terminal_placement`` so a raw command-line launch lands
    exactly where a Notes-originated launch would. Missing tools or a failed
    lookup soft-fail without disturbing any other window.

    Parameters: pid: Spawned terminal process id.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        ready_windows: Optional collector for mapped and placed XIDs. Suppresses individual tiling.
        include_minimized: Match iconified windows for background placement.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace rescans.
        attempts: Maximum workspace rescan rounds before giving up.
        delay: Seconds waited between workspace rescan rounds.

    Returns: True when at least one window was placed successfully.
    """
    print(f"pid={pid} workspace={workspace} monitor={monitor} tile={tile} ready_windows={ready_windows} "
          f"include_minimized={include_minimized} which={which} run={run} sleep={sleep} attempts={attempts} delay={delay}")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        print(False)
        return False
    result = _place_windows(
        lambda xdotool, runner: _window_ids_for_pid(
            pid, xdotool=xdotool, run=runner, wait=ready_windows is None,
            include_minimized=include_minimized,
        ),
        target=f"pid={pid}",
        workspace=workspace,
        monitor=monitor,
        tile=tile,
        auto_grid=ready_windows is None,
        ready_windows=ready_windows,
        which=which,
        run=run,
        sleep=sleep,
        attempts=attempts,
        delay=delay,
    )
    print(result)
    return result


def place_terminal_process_on_monitor(
    pid: int,
    monitor: int,
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Move every visible X11 window owned by ``pid`` to ``monitor``.

    Compatibility surface over :func:`place_terminal_process` for callers that
    only route the monitor.

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor from Phrase Automation (1 through 6).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when at least one terminal window was moved successfully.
    """
    return place_terminal_process(pid, monitor=monitor, which=which, run=run)


def _placement_runner_argv(
    pid: int,
    workspace: int | None,
    monitor: int | None,
    tile: str | None,
    *,
    window_id: str = "",
) -> list[str]:
    """Build the argv that runs this module as a standalone placement runner.

    Args:
        pid: Spawned terminal process id; ignored when ``window_id`` is given.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
        window_id: X11 window id for an in-place launch, or ``""`` to use
            ``pid``.

    Returns:
        A full interpreter argv; only the resolved fields are passed on.
    """
    argv = [
        sys.executable or "python3",
        str(Path(__file__).resolve()),
    ]
    argv.extend(["--window", window_id] if window_id else ["--pid", str(pid)])
    if workspace is not None:
        argv.extend(["--workspace", str(workspace)])
    if monitor is not None:
        argv.extend(["--monitor", str(monitor)])
    if tile is not None:
        argv.extend(["--tile", tile])
    return argv


def schedule_terminal_placement(
    pid: int,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
) -> None:
    """Place a newly spawned terminal once its X11 window maps.

    The work runs in a **detached child process**, not a thread. Agent launchers
    spawn the terminal and then immediately exec the agent or exit, so a
    background thread is torn down at interpreter shutdown long before the
    Kitty window is mapped and findable by pid — placement would be scheduled
    and silently never applied. The detached runner survives that exit.

    Args:
        pid: Spawned terminal process id.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
    """
    try:
        subprocess.Popen(
            _placement_runner_argv(pid, workspace, monitor, tile),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning(
            "terminal placement runner spawn failed pid=%s: %s; placing inline",
            pid,
            exc,
        )
        place_terminal_process(
            pid, workspace=workspace, monitor=monitor, tile=tile
        )
        return
    logger.info(
        "terminal placement scheduled pid=%s workspace=%s monitor=%s tile=%s",
        pid,
        workspace,
        monitor,
        tile,
    )


def schedule_window_placement(
    window_id: str,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
) -> None:
    """Place the terminal window an in-place launch is about to exec inside.

    An in-place attach replaces this process with ``tmux attach``, so the move
    must run in a **detached child process** scheduled before the exec — the
    same reason :func:`schedule_terminal_placement` detaches. There is no
    inline fallback: placing inline here would block the agent launch behind
    the workspace settle loop.

    Args:
        window_id: X11 window id of the terminal running the launch.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
    """
    window_id = (window_id or "").strip()
    if not window_id:
        logger.debug("window placement skipped: no window id for in-place launch")
        return
    if workspace is None and monitor is None and tile is None:
        logger.debug(
            "window placement skipped window=%s: nothing to place", window_id
        )
        return
    try:
        subprocess.Popen(
            _placement_runner_argv(0, workspace, monitor, tile, window_id=window_id),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning(
            "window placement runner spawn failed window=%s: %s", window_id, exc
        )
        return
    logger.info(
        "window placement scheduled window=%s workspace=%s monitor=%s tile=%s",
        window_id,
        workspace,
        monitor,
        tile,
    )


def schedule_terminal_monitor_placement(pid: int, monitor: int) -> None:
    """Schedule a monitor-only placement (compatibility surface).

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor.
    """
    schedule_terminal_placement(pid, monitor=monitor)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one detached placement for a spawned terminal or a known window.

    ``--pid`` places every window a freshly spawned terminal maps; ``--window``
    places the single already-mapped window an in-place launch runs inside.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        ``0`` when at least one window was placed, otherwise ``1``.
    """
    parser = argparse.ArgumentParser(
        description="Place a spawned terminal on its project workspace."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--pid", type=int, default=None, help="Terminal process id.")
    target.add_argument(
        "--window", default=None, help="X11 window id of an in-place launch."
    )
    parser.add_argument("--workspace", type=int, default=None, help="1-based workspace.")
    parser.add_argument("--monitor", type=int, default=None, help="1-based monitor.")
    parser.add_argument(
        "--tile", choices=TILE_MODES, default=None, help="Half-screen tile mode."
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.window:
        placed = place_terminal_window(
            args.window,
            workspace=args.workspace,
            monitor=args.monitor,
            tile=args.tile,
        )
    else:
        placed = place_terminal_process(
            args.pid,
            workspace=args.workspace,
            monitor=args.monitor,
            tile=args.tile,
        )
    return 0 if placed else 1


if __name__ == "__main__":
    raise SystemExit(main())
