"""scripts/acc_cli_windows.py — finished slice.
"""
from __future__ import annotations


import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any




def _window_mapping(window: Any) -> Mapping[str, Any] | None:
    """Return one status row as a mapping.

    Parameters: window - a window mapping or an object with as_dict.

    Returns: the mapping, or None when the row cannot be read.
    """
    print(f"window={window}")
    if isinstance(window, Mapping):
        print(window)
        return window
    as_dict = getattr(window, "as_dict", None)
    if not callable(as_dict):
        print(None)
        return None
    payload = as_dict()
    if not isinstance(payload, Mapping):
        print(None)
        return None
    print(payload)
    return payload


def remember_finished_cli_windows(
    windows: Iterable[Any] | None,
    *,
    state_dir: Path | str | None = None,
    env_file: Path | str | None = None,
) -> tuple[str, ...]:
    """Record CLI instances that finished and remember who is still in progress.

    Parameters: windows - status rows or window mappings from one publisher
        tick; state_dir - tracker state directory that stores the previous
        in-progress set; env_file - optional env file override.

    Returns: the finished instance ids now stored in the env record.
    """
    print(f"windows={windows} state_dir={state_dir} env_file={env_file}")
    previous = _read_active_instance_ids(state_dir)
    live_ids: list[str] = []
    finished: list[str] = []
    seen_live: set[str] = set()
    seen_finished: set[str] = set()
    for window in windows or ():
        mapping = _window_mapping(window)
        identified = _identifier_for_window(mapping) if mapping is not None else None
        if identified is None:
            continue
        instance_id = str(identified.get("instance_id") or "")
        if not instance_id or instance_id in seen_live:
            continue
        seen_live.add(instance_id)
        live_ids.append(instance_id)
        if not _is_in_progress(identified):
            seen_finished.add(instance_id)
            finished.append(instance_id)
    for instance_id in previous:
        if instance_id not in seen_live and instance_id not in seen_finished:
            seen_finished.add(instance_id)
            finished.append(instance_id)
    active = [instance_id for instance_id in live_ids if instance_id not in seen_finished]
    recorded = record_done_instance_ids(finished, env_file)
    _write_active_instance_ids(state_dir, active)
    print(recorded)
    return recorded


def parse_cli_window_selector(
    selector: str | None,
) -> tuple[str, tuple[int, ...]] | None:
    """Parse an id list, all, or a 1-based workspace range.

    Parameters: selector - raw text such as 2,4, all, or WS1-8.

    Returns: the selector kind and its numbers, or None when it is not a
        supported selector.
    """
    print(f"selector={selector}")
    text = str(selector or "").strip()
    if text.lower() == "all":
        result = ("all", ())
        print(result)
        return result
    workspace = _WORKSPACE_RANGE.fullmatch(text)
    if workspace:
        start = int(workspace.group(1))
        end = int(workspace.group(2))
        if start < 1 or end < start:
            print(None)
            return None
        result = ("workspaces", (start, end))
        print(result)
        return result
    if not _ID_LIST.fullmatch(text):
        print(None)
        return None
    result = ("ids", tuple(int(part.strip()) for part in text.split(",")))
    print(result)
    return result


def load_published_cli_windows(
    state_dir: Path | str | None = None,
) -> tuple[Mapping[str, Any], ...]:
    """Read the published display-id rows.

    Parameters: state_dir - tracker state directory, or None for the default.

    Returns: window rows from cli_window_ids.json, or an empty tuple.
    """
    print(f"state_dir={state_dir}")
    path = cli_window_ids_path(state_dir)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        print(())
        return ()
    rows = payload.get("windows") if isinstance(payload, dict) else None
    result = tuple(row for row in rows or () if isinstance(row, Mapping))
    print(result)
    return result


def read_done_instance_ids(env_file: Path | str | None = None) -> tuple[str, ...]:
    """Read the finished instance ids from the runtime env record.

    Parameters: env_file - optional env file override.

    Returns: finished instance ids in first-seen order.
    """
    print(f"env_file={env_file}")
    path = cli_window_env_path(env_file)
    if path is None:
        result = parse_done_instance_ids(os.environ.get(DONE_ENV_NAME, ""))
        print(result)
        return result
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        text = ""
    result = parse_done_instance_ids(text)
    print(result)
    return result
