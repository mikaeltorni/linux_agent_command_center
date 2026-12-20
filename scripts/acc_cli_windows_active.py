"""scripts/acc_cli_windows.py — active slice.
"""
from __future__ import annotations


import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path




def record_done_instance_ids(
    instance_ids: Iterable[str] | None,
    env_file: Path | str | None = None,
) -> tuple[str, ...]:
    """Merge finished instance ids into the runtime env file.

    Parameters: instance_ids - instance ids that finished; env_file - optional
        env file override.

    Returns: the finished ids now recorded, in first-seen order.
    """
    print(f"instance_ids={instance_ids} env_file={env_file}")
    path = cli_window_env_path(env_file)
    incoming: list[str] = []
    seen_in: set[str] = set()
    for raw in instance_ids or ():
        item = str(raw or "").strip()
        if item and item not in seen_in:
            seen_in.add(item)
            incoming.append(item)
    if path is None:
        current = parse_done_instance_ids(os.environ.get(DONE_ENV_NAME, ""))
        print(current)
        return current
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        text = ""
    existing = parse_done_instance_ids(text)
    if not incoming:
        print(existing)
        return existing
    merged = list(existing)
    seen = set(existing)
    for item in incoming:
        if item not in seen:
            seen.add(item)
            merged.append(item)
    result = tuple(merged)
    if result != existing:
        _replace_text_file(path, _rewrite_env_text(text, result))
    os.environ[DONE_ENV_NAME] = ",".join(result)
    print(result)
    return result


def _active_instance_path(state_dir: Path | str | None) -> Path:
    """Return the file that remembers which CLI instances were in progress.

    Parameters: state_dir - tracker state directory, or None for the default.

    Returns: the cli_window_active.json path.
    """
    print(f"state_dir={state_dir}")
    root = Path(state_dir) if state_dir is not None else cli_window_ids_path().parent
    path = root / CLI_WINDOW_ACTIVE_FILENAME
    print(path)
    return path


def _read_active_instance_ids(state_dir: Path | str | None) -> tuple[str, ...]:
    """Read the in-progress instance ids saved by the previous tick.

    Parameters: state_dir - tracker state directory, or None for the default.

    Returns: the saved instance ids, or an empty tuple when the file is missing.
    """
    print(f"state_dir={state_dir}")
    path = _active_instance_path(state_dir)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        print(())
        return ()
    raw = payload.get("instance_ids") if isinstance(payload, dict) else None
    found: list[str] = []
    seen: set[str] = set()
    for item in raw or ():
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            found.append(text)
    result = tuple(found)
    print(result)
    return result


def _write_active_instance_ids(
    state_dir: Path | str | None,
    instance_ids: Iterable[str],
) -> None:
    """Save the instance ids that are still in progress.

    Parameters: state_dir - tracker state directory, or None for the default;
        instance_ids - in-progress instance ids.

    Returns: None.
    """
    print(f"state_dir={state_dir} instance_ids={instance_ids}")
    stored: list[str] = []
    seen: set[str] = set()
    for item in instance_ids:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            stored.append(text)
    body = json.dumps({"instance_ids": stored})
    _replace_text_file(_active_instance_path(state_dir), body)
    print(None)
