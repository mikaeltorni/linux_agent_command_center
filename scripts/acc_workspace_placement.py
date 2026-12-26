"""Give the remaining Python callers the native workspace placement in `src/placement/`.

The program `acc-workspace-placement` replaces the former command line of this file.
"""
from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import acc_native
from acc_logging_utils import get_logger

logger = get_logger("acc_workspace_placement")
PROGRAM = "acc-workspace-placement"
NOTES_FILE_ENV = "KBW_NOTES_FILE"
HOTKEYS_BUS = "org.gnome.shell.extensions.MonitorWindowHotkeys"
TILE_METHODS = {"right": "TileRightHalf", "left": "TileLeftHalf", "top": "TileTopHalf", "bottom": "TileBottomHalf"}


@dataclass(frozen=True)
class ProjectPlacement:
    """Desktop placement one project asks for; numbers start at 1 and `None` leaves a part alone."""

    workspace: int | None = None
    monitor: int | None = None
    tile: str | None = None

    def __bool__(self) -> bool:
        """Tell whether this placement moves any window.

        Parameters: self - placement.
        Returns: True when a workspace, monitor or tile is set.
        """
        print(f"self={self}", file=sys.stderr)
        result = any(value is not None for value in asdict(self).values())
        print(result, file=sys.stderr)
        return result


def _query(project_path: str, launch_env: Mapping[str, str] | None, registry_rows: Iterable[Any]) -> dict[str, Any]:
    """Select the notes links of a session without passing its other variables on.

    Parameters: project_path - checkout; launch_env - session environment; registry_rows - other sessions.
    Returns: request fields.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    environments = [row.get("launch_env") for row in registry_rows if isinstance(row, dict)]
    result = {
        "project_path": str(project_path or ""),
        "launch_notes": str((launch_env or {}).get(NOTES_FILE_ENV) or ""),
        "other_notes": [str(env.get(NOTES_FILE_ENV) or "") for env in environments if isinstance(env, dict)],
    }
    print(result, file=sys.stderr)
    return result


def candidate_notes_files(
    project_path: str, *, launch_env: Mapping[str, str] | None = None, registry_rows: Iterable[Any] = (),
) -> list[Path]:
    """List the notes documents that may describe a project, best first.

    Parameters: project_path - checkout; launch_env - session environment; registry_rows - other sessions.
    Returns: distinct paths, which may not exist.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    fields = _query(project_path, launch_env, registry_rows)
    result = [Path(path) for path in acc_native.call(logger, "placement_notes", **fields)]
    print(result, file=sys.stderr)
    return result


def resolve_project_placement(
    project_path: str, *, launch_env: Mapping[str, str] | None = None, registry_rows: Iterable[Any] = (),
    notes_files: Sequence[Path] | None = None,
) -> ProjectPlacement:
    """Resolve a project's placement, falling back to the default workspace.

    Parameters: project_path - checkout; launch_env - session environment; registry_rows - other sessions;
        notes_files - documents to use in place of the discovered ones.
    Returns: the placement; raises RuntimeError when the shared project settings are unusable.
    """
    print(f"project_path={project_path} notes_files={notes_files}", file=sys.stderr)
    files = None if notes_files is None else [str(path) for path in notes_files]
    fields = _query(project_path, launch_env, registry_rows)
    result = ProjectPlacement(**acc_native.call(logger, "placement_resolve", notes_files=files, **fields))
    print(result, file=sys.stderr)
    return result


def default_placement_monitor(configured: int | None) -> int | None:
    """Use a configured monitor or GNOME's primary one.

    Parameters: configured - monitor of the project, or None.
    Returns: a monitor number, or None when it is unknown.
    """
    print(f"configured={configured}", file=sys.stderr)
    result = configured if configured is not None else acc_native.call(logger, "primary_monitor")
    print(result, file=sys.stderr)
    return result


def place_terminal_process(
    pid: int, *, workspace: int | None = None, monitor: int | None = None, tile: str | None = None,
    ready_windows: list[str] | None = None, include_minimized: bool = False,
) -> bool:
    """Place the windows of a terminal process now.

    Parameters: pid - terminal process; workspace, monitor, tile - target, or None to leave a part alone;
        ready_windows - receives placed windows and turns grid tiling off; include_minimized - match them too.
    Returns: True when a window was placed.
    """
    print(f"pid={pid} workspace={workspace} monitor={monitor} tile={tile}", file=sys.stderr)
    outcome = acc_native.call(
        logger, "placement_run", pid=max(0, int(pid)), workspace=workspace, monitor=monitor, tile=tile,
        restoring=ready_windows is not None, include_minimized=include_minimized,
    )
    if ready_windows is not None:
        ready_windows.extend(outcome["ready"])
    print(outcome["placed"], file=sys.stderr)
    return outcome["placed"]


def _schedule(**job: Any) -> None:
    """Start the detached placement program.

    Parameters: job - target window or process and its place.
    Returns: None. A failure is logged, because an agent launch must continue.
    """
    print(f"job={job}", file=sys.stderr)
    folder = Path(__file__).resolve().parent
    paths = [folder / PROGRAM, folder.parent / "target/release" / PROGRAM]
    program = next((str(path) for path in paths if path.is_file()), PROGRAM)
    try:
        acc_native.call(logger, "placement_schedule", program=program, job=job)
    except (OSError, RuntimeError) as error:
        logger.warning("terminal placement did not start: %s", error)
    print(None, file=sys.stderr)


def schedule_terminal_placement(
    pid: int, workspace: int | None = None, monitor: int | None = None, tile: str | None = None,
) -> None:
    """Place a spawned terminal once its window is mapped.

    Parameters: pid - terminal process; workspace, monitor, tile - target, or None to leave a part alone.
    Returns: None.
    """
    print(f"pid={pid} workspace={workspace} monitor={monitor} tile={tile}", file=sys.stderr)
    if pid > 0:
        _schedule(pid=pid, workspace=workspace, monitor=monitor, tile=tile)
    print(None, file=sys.stderr)


def schedule_window_placement(
    window_id: str, workspace: int | None = None, monitor: int | None = None, tile: str | None = None,
) -> None:
    """Place the terminal that an agent is about to take over.

    Parameters: window_id - X11 window; workspace, monitor, tile - target, or None to leave a part alone.
    Returns: None.
    """
    print(f"window_id={window_id} workspace={workspace} monitor={monitor} tile={tile}", file=sys.stderr)
    window = (window_id or "").strip()
    if window and (workspace, monitor, tile) != (None, None, None):
        _schedule(window=window, workspace=workspace, monitor=monitor, tile=tile)
    print(None, file=sys.stderr)


def current_window_id() -> str:
    """Name the terminal window this process runs in.

    Parameters: none.
    Returns: the window ID, or an empty text.
    """
    print("parameters=none", file=sys.stderr)
    result = acc_native.call(logger, "current_window")
    print(result, file=sys.stderr)
    return result


def current_window_wm_class() -> str:
    """Read the window class of the terminal this process runs in.

    Parameters: none.
    Returns: the class, or an empty text.
    """
    print("parameters=none", file=sys.stderr)
    result = acc_native.call(logger, "current_window_class")
    print(result, file=sys.stderr)
    return result


def tile_half_method(tile: str) -> str:
    """Name the extension method of a tile, for the rate-limit window restore.

    Parameters: tile - tile name.
    Returns: the method, or an empty text for an unsupported name.
    """
    print(f"tile={tile}", file=sys.stderr)
    result = TILE_METHODS.get((tile or "").strip().lower(), "")
    print(result, file=sys.stderr)
    return result


def call_window_hotkey_method(
    window_id: str, method_name: str, *, xdotool: str, gdbus: str, run: Callable[..., Any] = subprocess.run,
) -> bool:
    """Activate a window and call one monitor hotkey on it, for the rate-limit window restore.

    Parameters: window_id - X11 window; method_name - extension method; xdotool, gdbus - programs; run - runner.
    Returns: True when the extension accepted the call.
    """
    print(f"window_id={window_id} method_name={method_name}", file=sys.stderr)
    commands = (
        [xdotool, "windowactivate", "--sync", window_id],
        [gdbus, "call", "--session", "--dest", HOTKEYS_BUS, "--object-path",
         "/org/gnome/shell/extensions/monitor_window_hotkeys", "--method", f"{HOTKEYS_BUS}.{method_name}"],
    )
    result = True
    for command in commands:
        try:
            result = run(command, check=False, capture_output=True, text=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired) as error:
            logger.warning("window hotkey failed window=%s: %s", window_id, error)
            result = False
        if not result:
            break
    print(result, file=sys.stderr)
    return result
