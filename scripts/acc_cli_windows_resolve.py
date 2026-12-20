"""scripts/acc_cli_windows.py — resolve slice.
"""
from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any




def resolve_cli_window_selection(
    selection: tuple[str, tuple[int, ...]] | None,
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[tuple[int, ...], tuple[str, ...] | None]:
    """Choose the display ids to list and the instances to wait for.

    Parameters: selection - parsed selector; windows - published in-progress
        window rows.

    Returns: display ids, and their instance ids, or None when no in-progress
        window matches.
    """
    print(f"selection={selection} windows={windows}")
    if not isinstance(selection, tuple) or len(selection) != 2:
        print(((), None))
        return (), None
    kind, values = selection
    by_display: dict[int, Mapping[str, Any]] = {}
    for row in windows or ():
        if not isinstance(row, Mapping) or isinstance(row.get("display_id"), bool):
            continue
        try:
            number = int(row.get("display_id"))
        except (TypeError, ValueError):
            continue
        instance_id = str(row.get("instance_id") or "").strip()
        if instance_id and number not in by_display:
            by_display[number] = row
    if kind == "ids":
        display_ids = tuple(int(number) for number in values)
        found: list[str] = []
        for number in display_ids:
            row = by_display.get(number)
            instance_id = str((row or {}).get("instance_id") or "").strip()
            if row is None or not instance_id or not published_window_is_in_progress(row):
                print((display_ids, None))
                return display_ids, None
            found.append(instance_id)
        result = (display_ids, tuple(found))
        print(result)
        return result
    start, end = values if kind == "workspaces" and len(values) == 2 else (1, 10**9)
    matched: list[tuple[int, str]] = []
    for number, row in by_display.items():
        if not published_window_is_in_progress(row):
            continue
        if kind == "workspaces":
            desktop = row.get("desktop")
            if isinstance(desktop, bool):
                continue
            try:
                desktop_number = int(desktop)
            except (TypeError, ValueError):
                continue
            if desktop_number < start - 1 or desktop_number > end - 1:
                continue
        elif kind != "all":
            print(((), None))
            return (), None
        matched.append((number, str(row.get("instance_id") or "")))
    matched.sort(key=lambda item: item[0])
    if not matched:
        print(((), None))
        return (), None
    result = (
        tuple(number for number, _instance_id in matched),
        tuple(instance_id for _number, instance_id in matched),
    )
    print(result)
    return result


NO_IN_PROGRESS_MESSAGE = (
    "no instances detected that are in progress with these ids, or at all"
)


def refuse_when_no_cli_windows_match() -> int:
    """Stop the chain when the selector matches no in-progress CLI window.

    Parameters: none.

    Returns: the non-zero status that stops a chained command.
    """
    print("parameters=none")
    print(NO_IN_PROGRESS_MESSAGE)
    print(1)
    return 1


def wait_for_selected_cli_windows(
    selection: tuple[str, tuple[int, ...]] | None,
    *,
    state_dir: Path | str | None = None,
    env_file: Path | str | None = None,
    poll_seconds: float = 0.2,
    sleep: Any = time.sleep,
) -> int:
    """Wait until the selected CLI instances are recorded done.

    Parameters: selection - parsed id list, all, or workspace range, or None
        when the selector is unsupported; state_dir - tracker state directory;
        env_file - optional env file override; poll_seconds - delay between
        env reads; sleep - sleeper used between reads.

    Returns: 0 when every snapshotted instance is recorded done, otherwise 1.
    """
    print(
        f"selection={selection} state_dir={state_dir} env_file={env_file} "
        f"poll_seconds={poll_seconds} sleep={sleep}"
    )
    if not isinstance(selection, tuple):
        code = refuse_when_no_cli_windows_match()
        print(code)
        return code
    windows = load_published_cli_windows(state_dir)
    display_ids, instance_ids = resolve_cli_window_selection(selection, windows)
    format_selected_cli_window_details(
        display_ids,
        windows,
        load_status_snapshot(state_dir),
    )
    if instance_ids is None:
        code = refuse_when_no_cli_windows_match()
        print(code)
        return code
    while True:
        if selected_instances_are_recorded(
            instance_ids,
            read_done_instance_ids(env_file),
        ):
            print(0)
            return 0
        sleep(poll_seconds)
