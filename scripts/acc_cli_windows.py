"""Give Python callers the native window numbers and finish records of `src/cli_windows/`."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import acc_native
from acc_logging_utils import get_logger

logger = get_logger("acc_cli_windows")

DONE_ENV_NAME = "ACC_CLI_WINDOW_DONE"
NO_IN_PROGRESS_MESSAGE = "no instances detected that are in progress with these ids, or at all"


def _text(path: Path | str | None) -> str | None:
    """Prepare an optional path for the native library.

    Parameters: path - path or None.
    Returns: its text or None.
    """
    print(f"path={path}", file=sys.stderr)
    result = None if path is None else str(path)
    print(result, file=sys.stderr)
    return result


def assign_present_cli_window_ids(
    windows: Iterable[Mapping[str, Any]] | None, state_dir: Path | None = None
) -> tuple[dict[str, Any], ...]:
    """Number every identifiable window; a number is never used again.

    Parameters: windows - live windows; state_dir - state folder or None for the default.
    Returns: windows in desktop order with instance_id, in_progress and display_id.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    rows = [dict(row) for row in windows or () if isinstance(row, Mapping)]
    result = tuple(acc_native.call(logger, "cli_window_assign", windows=rows, state_dir=_text(state_dir)))
    print(f"numbered={len(result)}", file=sys.stderr)
    return result


def publish_cli_window_ids(windows: Iterable[Mapping[str, Any]] | None, path: Path | None = None) -> bool:
    """Publish numbered windows for terminals and other programs.

    Parameters: windows - numbered windows; path - target file or None for the default.
    Returns: True when the file was replaced.
    """
    print(f"path={path}", file=sys.stderr)
    rows = [dict(row) for row in windows or () if isinstance(row, Mapping)]
    try:
        acc_native.call(logger, "cli_window_publish", windows=rows, path=_text(path))
        result = True
    except (RuntimeError, TypeError, ValueError) as error:
        logger.warning("Window numbers were not published: %s", error)
        result = False
    print(result, file=sys.stderr)
    return result


def remember_finished_cli_windows(
    windows: Iterable[Any] | None, *, state_dir: Path | str | None = None, env_file: Path | str | None = None
) -> tuple[str, ...]:
    """Record agents that finished or whose window vanished since the last call.

    Parameters: windows - rows, or objects with as_dict; state_dir - state folder; env_file - tracker environment file.
    Returns: every recorded identity. Raises OSError when a file cannot be changed.
    """
    print(f"state_dir={state_dir} env_file={env_file}", file=sys.stderr)
    fields = ("instance_id", "note_id", "tmux_name", "key", "in_progress", "phase")
    rows = [row if isinstance(row, Mapping) else row.as_dict() for row in windows or ()]
    rows = [{name: row[name] for name in fields if name in row} for row in rows]
    try:
        found = acc_native.call(
            logger, "cli_window_remember", windows=rows, state_dir=_text(state_dir), env_file=_text(env_file)
        )
    except RuntimeError as error:
        raise OSError(str(error)) from error
    result = tuple(found)
    print(f"recorded={len(result)}", file=sys.stderr)
    return result


def wait_for_selected_cli_windows(
    selector: str | None,
    *,
    state_dir: Path | str | None = None,
    env_file: Path | str | None = None,
    poll_seconds: float = 0.2,
    sleep: Callable[[float], Any] = time.sleep,
) -> int:
    """Describe the selected windows and wait until all of them have finished.

    Parameters: selector - `all`, `WS1-3` or `2,4`; state_dir - state folder; env_file - tracker
        environment file; poll_seconds - pause between checks; sleep - pause function.
    Returns: 0 when all finished, 1 when no working window matches.
    """
    print(f"selector={selector}", file=sys.stderr)
    answer = acc_native.call(logger, "cli_window_select", selector=str(selector or ""), state_dir=_text(state_dir))
    for line in answer["details"]:
        print(line)
    waiting = answer["instance_ids"]
    if waiting is None:
        print(NO_IN_PROGRESS_MESSAGE)
        print(1, file=sys.stderr)
        return 1
    # The loop stays in Python so that Ctrl+C can stop it.
    while not set(waiting) <= set(acc_native.call(logger, "cli_window_done", env_file=_text(env_file))):
        sleep(poll_seconds)
    print(0, file=sys.stderr)
    return 0
