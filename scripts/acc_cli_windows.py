"""Stable identifiers for Agent Command Center CLI windows.

Each outlined CLI window keeps one instance id. Later commands use that id
when a display number is reused.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acc_window_index import window_index_path

_CX_INDICATOR = re.compile(r"^CX\d+")
CLI_WINDOW_IDS_FILENAME = "cli_window_ids.json"


def identify_cli_windows(
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], ...]:
    """Give each CLI window one stable identifier.

    Parameters: windows - CLI window mappings that may carry note_id,
        tmux_name, key, or instance_id.

    Returns: one record per identifiable window, in the given order.
    """
    print(f"windows={windows}")
    records = []
    for window in windows or ():
        record = _identifier_for_window(window)
        if record is not None:
            records.append(record)
    result = tuple(records)
    print(result)
    return result


def _identifier_for_window(window: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Copy one window and attach its stable instance id.

    Parameters: window - one CLI window mapping, or None.

    Returns: the window plus instance_id, or None when it has no identity.
    """
    print(f"window={window}")
    if not isinstance(window, Mapping):
        print(None)
        return None
    instance_id = _instance_id(window)
    if not instance_id:
        print(None)
        return None
    record = dict(window)
    record["instance_id"] = instance_id
    print(record)
    return record


def _instance_id(window: Mapping[str, Any]) -> str:
    """Choose the stable id already stored on one window.

    Parameters: window - one CLI window mapping.

    Returns: the first non-blank instance, note, tmux, or key id.
    """
    print(f"window={window}")
    for field in ("instance_id", "note_id", "tmux_name", "key"):
        value = str(window.get(field) or "").strip()
        if value:
            print(value)
            return value
    print("")
    return ""


def assign_in_progress_ids(
    windows: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], ...]:
    """Number the in-progress CLI windows from 0 through the last one.

    Parameters: windows - CLI window mappings, including the current window
        when it is in progress.

    Returns: in-progress windows in display order, each with display_id.
    """
    print(f"windows={windows}")
    identified = identify_cli_windows(windows)
    active = [
        (index, row)
        for index, row in enumerate(identified)
        if _is_in_progress(row)
    ]
    active.sort(key=_display_sort_key)
    numbered = []
    for display_id, (_index, row) in enumerate(active):
        record = dict(row)
        record["display_id"] = display_id
        numbered.append(record)
    result = tuple(numbered)
    print(result)
    return result


def _is_in_progress(window: Mapping[str, Any]) -> bool:
    """Return whether one identified window still counts as in progress.

    Parameters: window - one identified CLI window mapping.

    Returns: False when the window is explicitly idle or phase DONE.
    """
    print(f"window={window}")
    if "in_progress" in window and window.get("in_progress") is not None:
        result = bool(window.get("in_progress"))
        print(result)
        return result
    phase = str(window.get("phase") or "").strip().upper()
    result = phase != "DONE"
    print(result)
    return result


def _display_sort_key(item: tuple[int, Mapping[str, Any]]) -> tuple[int, int, int, int]:
    """Order one in-progress window by workspace, then position, then input.

    Parameters: item - pair of original index and identified window.

    Returns: a sort key that keeps the current window in the numbered set.
    """
    print(f"item={item}")
    index, window = item
    desktop = window.get("desktop")
    try:
        desktop_key = int(desktop) if desktop is not None else 10**9
    except (TypeError, ValueError):
        desktop_key = 10**9
    try:
        y_key = int(window.get("y") or 0)
    except (TypeError, ValueError):
        y_key = 0
    try:
        x_key = int(window.get("x") or 0)
    except (TypeError, ValueError):
        x_key = 0
    key = (desktop_key, y_key, x_key, index)
    print(key)
    return key


@dataclass(frozen=True)
class WindowIdPaint:
    """White digits drawn with no filled background."""

    text: str
    rgb: tuple[int, int, int]
    background: None
    filled: bool
    x: int
    y: int


def cx_indicator_token(text: str | None) -> str:
    """Return the leading CXn token from one banner string.

    Parameters: text - banner text that may start with CX and a number.

    Returns: the CX token, or an empty string when the text has none.
    """
    print(f"text={text}")
    match = _CX_INDICATOR.match(str(text or "").strip())
    result = match.group(0) if match else ""
    print(result)
    return result


def paint_cli_window_id(
    display_id: int | None,
    *,
    banner_box: tuple[int, int, int, int] | None,
    cx_text: str | None = "",
    cx_text_width: int = 0,
    pad_x: int = 0,
) -> WindowIdPaint | None:
    """Place one white window id just outside the CX indicator's black chip.

    Parameters: display_id - contiguous in-progress id, or None when the
        window is not numbered; banner_box - left, top, width, and height of
        the chip the number sits beside; cx_text - banner text that may start
        with CXn; cx_text_width - pixel width of that CX token; pad_x -
        horizontal padding inside the chip, which the digits must not cover.

    Returns: the unfilled white paint, or None when there is nothing to show.
    """
    print(
        f"display_id={display_id} banner_box={banner_box} "
        f"cx_text={cx_text} cx_text_width={cx_text_width} pad_x={pad_x}"
    )
    if isinstance(display_id, bool) or banner_box is None:
        print(None)
        return None
    try:
        number = int(display_id)
        box_x = int(banner_box[0])
        box_y = int(banner_box[1])
        box_width = int(banner_box[2])
        token_width = int(cx_text_width or 0)
        padding = int(pad_x or 0)
    except (TypeError, ValueError, IndexError):
        print(None)
        return None
    if number < 0:
        print(None)
        return None
    banner_right = box_x + box_width
    token = cx_indicator_token(cx_text)
    token_right = box_x + padding + token_width if token else banner_right
    # Digits start at the chip's right edge so they are not on its black pad.
    # A chip narrower than the CX token still keeps the number to the token's right.
    origin_x = banner_right if banner_right >= token_right else token_right
    paint = WindowIdPaint(
        text=str(number),
        rgb=(255, 255, 255),
        background=None,
        filled=False,
        x=origin_x,
        y=box_y,
    )
    print(paint)
    return paint


def cli_window_ids_path(state_dir: Path | None = None) -> Path:
    """Return the published CLI window id file.

    Parameters: state_dir - optional state root; the tracker default is used
        when this is omitted.

    Returns: the cli_window_ids.json path beside the workspace index.
    """
    print(f"state_dir={state_dir}")
    path = window_index_path(state_dir).with_name(CLI_WINDOW_IDS_FILENAME)
    print(path)
    return path


def publish_cli_window_ids(
    windows: Iterable[Mapping[str, Any]] | None,
    path: Path | None = None,
) -> bool:
    """Write the display ids the outline helper is showing.

    Parameters: windows - numbered in-progress window records; path - optional
        JSON target.

    Returns: True when the file was replaced.
    """
    print(f"windows={windows} path={path}")
    target = Path(path) if path is not None else cli_window_ids_path()
    payload = {
        "windows": [
            {
                "instance_id": str(row.get("instance_id") or ""),
                "display_id": int(row.get("display_id") or 0),
                "note_id": str(row.get("note_id") or row.get("instance_id") or ""),
                "desktop": row.get("desktop"),
                "x": row.get("x"),
                "y": row.get("y"),
            }
            for row in windows or ()
            if isinstance(row, Mapping)
        ]
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.name}.",
            delete=False,
        )
        try:
            with handle:
                json.dump(payload, handle)
            os.replace(handle.name, target)
        except OSError:
            os.unlink(handle.name)
            raise
    except (OSError, TypeError, ValueError):
        print(False)
        return False
    print(True)
    return True
