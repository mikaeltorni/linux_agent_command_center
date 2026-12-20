"""scripts/acc_cli_windows.py — select slice.
"""
from __future__ import annotations


import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any




def selected_display_ids_are_done(
    display_ids: Iterable[int],
    windows: Iterable[Mapping[str, Any]] | None,
    done_ids: Iterable[str] | None,
) -> bool:
    """Return whether every selected display id is already recorded finished.

    Parameters: display_ids - requested display ids; windows - published rows
        with display_id and instance_id; done_ids - finished instance ids.

    Returns: True only when each id maps to one finished instance.
    """
    print(f"display_ids={display_ids} windows={windows} done_ids={done_ids}")
    by_display: dict[int, str] = {}
    for row in windows or ():
        if not isinstance(row, Mapping) or isinstance(row.get("display_id"), bool):
            continue
        try:
            number = int(row.get("display_id"))
        except (TypeError, ValueError):
            continue
        instance_id = str(row.get("instance_id") or "").strip()
        if instance_id and number not in by_display:
            by_display[number] = instance_id
    done = {str(item).strip() for item in done_ids or () if str(item).strip()}
    for number in display_ids:
        instance_id = by_display.get(int(number))
        if not instance_id or instance_id not in done:
            print(False)
            return False
    print(True)
    return True


def finish_selected_cli_windows(
    display_ids: Iterable[int] | None,
    *,
    state_dir: Path | str | None = None,
    env_file: Path | str | None = None,
) -> int:
    """Return 0 when every selected display id is already recorded done.

    Parameters: display_ids - parsed display ids, or None when the selector
        is not an id list; state_dir - tracker state directory; env_file -
        optional env file override.

    Returns: 0 when the chain may continue, otherwise 1.
    """
    print(f"display_ids={display_ids} state_dir={state_dir} env_file={env_file}")
    if not display_ids:
        print(1)
        return 1
    ready = selected_display_ids_are_done(
        display_ids,
        load_published_cli_windows(state_dir),
        read_done_instance_ids(env_file),
    )
    code = 0 if ready else 1
    print(code)
    return code


def _instance_ids_for_display_ids(
    display_ids: Iterable[int],
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[str, ...] | None:
    """Map each display id to the instance id published at the start of a wait.

    Parameters: display_ids - requested display ids; windows - published rows
        captured once for this wait.

    Returns: instance ids in selector order, or None when any id is absent.
    """
    print(f"display_ids={display_ids} windows={windows}")
    by_display: dict[int, str] = {}
    for row in windows or ():
        if not isinstance(row, Mapping) or isinstance(row.get("display_id"), bool):
            continue
        try:
            number = int(row.get("display_id"))
        except (TypeError, ValueError):
            continue
        instance_id = str(row.get("instance_id") or "").strip()
        if instance_id and number not in by_display:
            by_display[number] = instance_id
    found: list[str] = []
    for number in display_ids:
        instance_id = by_display.get(int(number))
        if not instance_id:
            print(None)
            return None
        found.append(instance_id)
    result = tuple(found)
    print(result)
    return result


def selected_instances_are_recorded(
    instance_ids: Iterable[str],
    done_ids: Iterable[str] | None,
) -> bool:
    """Return whether every snapshotted instance id is in the done record.

    Parameters: instance_ids - stable ids captured when the wait started;
        done_ids - finished instance ids from the env record.

    Returns: True when every snapshotted id is recorded done.
    """
    print(f"instance_ids={instance_ids} done_ids={done_ids}")
    done = {str(item).strip() for item in done_ids or () if str(item).strip()}
    result = all(instance_id in done for instance_id in instance_ids)
    print(result)
    return result


def load_status_snapshot(state_dir: Path | str | None = None) -> dict[str, Any]:
    """Read the published agent status snapshot.

    Parameters: state_dir - tracker state directory, or None for the default.

    Returns: the snapshot document, or an empty dict when it cannot be read.
    """
    print(f"state_dir={state_dir}")
    root = Path(state_dir) if state_dir is not None else cli_window_ids_path().parent
    path = root / "agent_status_snapshot.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        print({})
        return {}
    if not isinstance(payload, dict):
        print({})
        return {}
    print(payload)
    return payload
