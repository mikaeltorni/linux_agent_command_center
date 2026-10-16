"""Stable identifiers for Agent Command Center CLI windows.

Each outlined CLI window keeps one instance id and one durable numeric ID.
Closed windows retain their allocations; display numbers are never recycled.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acc_window_index import window_index_path

_CX_INDICATOR = re.compile(r"^CX\d+")
_ID_LIST = re.compile(r"^\d+(?:\s*,\s*\d+)*$")
_WORKSPACE_RANGE = re.compile(r"^WS(\d+)-(\d+)$", re.IGNORECASE)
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
    state_dir: Path | None = None,
) -> tuple[dict[str, Any], ...]:
    """Return in-progress windows with their permanent numeric IDs.

    Parameters: windows - CLI window mappings; state_dir - optional state root.
    Returns: active windows with durable display IDs.
    """
    print(f"windows={windows} state_dir={state_dir}")
    numbered = assign_present_cli_window_ids(windows, state_dir)
    result = tuple(row for row in numbered if row["in_progress"])
    print(result)
    return result


def assign_present_cli_window_ids(
    windows: Iterable[Mapping[str, Any]] | None,
    state_dir: Path | None = None,
) -> tuple[dict[str, Any], ...]:
    """Assign permanent numeric IDs to every identifiable outlined window.

    Parameters: windows - outlined CLI windows; state_dir - optional state root.
    Returns: windows in display order with durable display_id and in_progress.
    """
    print(f"windows={windows} state_dir={state_dir}")
    identified = identify_cli_windows(windows)
    ordered = sorted(enumerate(identified), key=_display_sort_key)
    rows = [dict(row, in_progress=_is_in_progress(row)) for _, row in ordered]
    result = _allocate_cli_window_ids(rows, state_dir) if rows else ()
    print(result)
    return result


def _seed_cli_window_ids(connection: sqlite3.Connection, state_dir: Path | None) -> None:
    """Import the last visible numbers when upgrading from positional IDs.

    Parameters: connection - locked ledger transaction; state_dir - state root.
    Returns: None.
    """
    print(f"connection={connection} state_dir={state_dir}")
    try:
        payload = json.loads(cli_window_ids_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    windows = payload.get("windows", ()) if isinstance(payload, dict) else ()
    for row in windows if isinstance(windows, list) else ():
        if not isinstance(row, dict):
            continue
        identity = _instance_id(row)
        number = row.get("display_id")
        if identity and type(number) is int and number >= 0:
            connection.execute(
                "INSERT OR IGNORE INTO ids(instance_id, display_id) VALUES (?, ?)",
                (identity, number),
            )
    print(None)


def _allocate_cli_window_ids(
    rows: list[dict[str, Any]], state_dir: Path | None,
) -> tuple[dict[str, Any], ...]:
    """Reserve durable IDs under a transaction shared by all helper processes.

    Parameters: rows - identified window records; state_dir - optional state root.
    Returns: records with committed numeric IDs; storage failures raise.
    """
    print(f"rows={rows} state_dir={state_dir}")
    path = cli_window_ids_path(state_dir).with_name("cli_window_id_ledger.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS ids "
                "(instance_id TEXT PRIMARY KEY, display_id INTEGER UNIQUE NOT NULL CHECK(display_id >= 0))"
            )
            if connection.execute("SELECT 1 FROM ids LIMIT 1").fetchone() is None:
                _seed_cli_window_ids(connection, state_dir)
            next_id = connection.execute("SELECT COALESCE(MAX(display_id), -1) + 1 FROM ids").fetchone()[0]
            for row in rows:
                stored = connection.execute(
                    "SELECT display_id FROM ids WHERE instance_id = ?", (row["instance_id"],)
                ).fetchone()
                if stored is None:
                    connection.execute(
                        "INSERT INTO ids(instance_id, display_id) VALUES (?, ?)",
                        (row["instance_id"], next_id),
                    )
                    row["display_id"] = next_id
                    next_id += 1
                else:
                    row["display_id"] = stored[0]
    finally:
        connection.close()
    result = tuple(rows)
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
    pad_y: int = 0,
) -> WindowIdPaint | None:
    """Place one white window id just outside the identity indicator's chip.

    Parameters: display_id - permanent numeric window id, or None when the window is
        not numbered; banner_box - left, top, width, and height of the chip
        the number sits beside; cx_text - banner text that may start with
        CXn; cx_text_width - pixel width of that CX token; pad_x - horizontal
        padding inside the chip, which the digits must not cover; pad_y -
        vertical padding that lines the digits up with the indicator text.

    Returns: the unfilled white paint, or None when there is nothing to show.
    """
    print(
        f"display_id={display_id} banner_box={banner_box} "
        f"cx_text={cx_text} cx_text_width={cx_text_width} pad_x={pad_x} "
        f"pad_y={pad_y}"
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
        padding_y = int(pad_y or 0)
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
        y=box_y + padding_y,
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
                **(
                    {"in_progress": bool(row.get("in_progress"))}
                    if "in_progress" in row and row.get("in_progress") is not None
                    else {}
                ),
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


DONE_ENV_NAME = "ACC_CLI_WINDOW_DONE"
CLI_WINDOW_ACTIVE_FILENAME = "cli_window_active.json"
_DONE_EXPORT = re.compile(rf"^export {DONE_ENV_NAME}=(.*)$")


def cli_window_env_path(env_file: Path | str | None = None) -> Path | None:
    """Return the runtime env file that records finished CLI instances.

    Parameters: env_file - explicit env file, or None to use
        ACC_CLI_WINDOW_ENV_FILE and then the sourced tracker env.

    Returns: the env file path, or None when a test must not touch the user's file.
    """
    print(f"env_file={env_file}")
    if env_file is not None and str(env_file).strip():
        path = Path(env_file)
        print(path)
        return path
    override = os.environ.get("ACC_CLI_WINDOW_ENV_FILE", "").strip()
    if override:
        path = Path(override)
        print(path)
        return path
    if os.environ.get("PYTEST_CURRENT_TEST"):
        print(None)
        return None
    path = Path.home() / ".config" / "codex-agent-tracker" / "env"
    print(path)
    return path


def _unquote_env_value(value: str) -> str:
    """Remove one pair of quotes and restore escaped single quotes.

    Parameters: value - the raw right-hand side of an export line.

    Returns: the stored text.
    """
    print(f"value={value}")
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1]
    text = text.replace("'\\''", "'")
    print(text)
    return text


def parse_done_instance_ids(text: str | None) -> tuple[str, ...]:
    """Read finished instance ids from one env file body.

    Parameters: text - env file text that may contain ACC_CLI_WINDOW_DONE.

    Returns: finished instance ids from the last export, in first-seen order.
    """
    print(f"text={text}")
    chosen = ""
    for line in str(text or "").splitlines():
        match = _DONE_EXPORT.match(line.strip())
        if match:
            chosen = match.group(1)
    raw = _unquote_env_value(chosen)
    found: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if item and item not in seen:
            seen.add(item)
            found.append(item)
    result = tuple(found)
    print(result)
    return result


def _format_done_export(instance_ids: Iterable[str]) -> str:
    """Format the finished-instance export line.

    Parameters: instance_ids - instance ids to store, in order.

    Returns: one single-quoted shell export line.
    """
    print(f"instance_ids={instance_ids}")
    joined = ",".join(str(item) for item in instance_ids)
    quoted = "'" + joined.replace("'", "'\\''") + "'"
    line = f"export {DONE_ENV_NAME}={quoted}"
    print(line)
    return line


def _rewrite_env_text(text: str, instance_ids: Iterable[str]) -> str:
    """Replace the finished-instance export and keep every other line.

    Parameters: text - current env file body; instance_ids - ids to store.

    Returns: the rewritten env file body.
    """
    print(f"text={text} instance_ids={instance_ids}")
    export_line = _format_done_export(instance_ids)
    kept = [
        line for line in str(text or "").splitlines()
        if not _DONE_EXPORT.match(line.strip())
    ]
    while kept and kept[-1] == "":
        kept.pop()
    kept.append(export_line)
    body = "\n".join(kept) + "\n"
    print(body)
    return body


def _replace_text_file(path: Path, body: str) -> None:
    """Atomically replace one text file.

    Parameters: path - destination file; body - full new text.

    Returns: None.
    """
    print(f"path={path} body={body}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=str(path.parent),
        prefix=f".{path.name}.",
        delete=False,
    )
    try:
        with handle:
            handle.write(body)
        os.replace(handle.name, path)
    except OSError:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    print(None)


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


def _snapshot_row_for_window(
    window: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Find the status row that belongs to one published CLI window.

    Parameters: window - one published window row; snapshot - agent status
        snapshot document.

    Returns: the matching status row, or an empty dict.
    """
    print(f"window={window} snapshot={snapshot}")
    by_note = snapshot.get("by_note_id") if isinstance(snapshot, Mapping) else None
    if not isinstance(by_note, Mapping):
        by_note = {}
    note = str(window.get("note_id") or window.get("instance_id") or "").strip()
    row = by_note.get(note) if note else None
    if isinstance(row, dict):
        print(row)
        return row
    for entry in snapshot.get("entries") or ():
        if not isinstance(entry, Mapping):
            continue
        identity = {
            str(entry.get("note_id") or ""),
            str(entry.get("tmux_name") or ""),
            str(entry.get("key") or ""),
        }
        if note and note in identity:
            found = dict(entry)
            print(found)
            return found
    print({})
    return {}


def _detail_line_for_window(
    display_id: int,
    window: Mapping[str, Any],
    snapshot_row: Mapping[str, Any],
) -> str:
    """Format one selected window, including its time estimate and observed skills.

    Parameters: display_id - the requested display id; window - published
        window fields, or an empty mapping when that id is not published;
        snapshot_row - matching status row, or an empty mapping.

    Returns: one detail line.
    """
    print(f"display_id={display_id} window={window} snapshot_row={snapshot_row}")
    estimate = snapshot_row.get("task_time_estimate")
    if not isinstance(estimate, Mapping):
        estimate = {}
    line = " ".join((
        f"id={display_id}",
        f"instance={window.get('instance_id') or ''}",
        f"note={window.get('note_id') or ''}",
        f"desktop={window.get('desktop')}",
        f"x={window.get('x')}",
        f"y={window.get('y')}",
        f"phase={snapshot_row.get('phase') or window.get('phase') or ''}",
        f"reason={snapshot_row.get('phase_reason') or ''}",
        f"tmux={snapshot_row.get('tmux_name') or window.get('tmux_name') or ''}",
        f"project={snapshot_row.get('project_path') or ''}",
        f"estimate={estimate.get('status') or 'unavailable'}",
        f"remaining_seconds={estimate.get('remaining_seconds')}",
        f"label={estimate.get('label') or ''}",
        f"skills={','.join(snapshot_row.get('loaded_skills') or [])}",
    ))
    print(line)
    return line


def format_selected_cli_window_details(
    display_ids: Iterable[int],
    windows: Iterable[Mapping[str, Any]] | None,
    snapshot: Mapping[str, Any] | None,
) -> str:
    """Describe every selected window with the details already published.

    Parameters: display_ids - requested display ids; windows - published
        window rows; snapshot - agent status snapshot, or None.

    Returns: one detail line per requested id.
    """
    print(f"display_ids={display_ids} windows={windows} snapshot={snapshot}")
    by_display: dict[int, Mapping[str, Any]] = {}
    for row in windows or ():
        if not isinstance(row, Mapping) or isinstance(row.get("display_id"), bool):
            continue
        try:
            number = int(row.get("display_id"))
        except (TypeError, ValueError):
            continue
        by_display.setdefault(number, row)
    document = snapshot if isinstance(snapshot, Mapping) else {}
    lines = []
    for number in display_ids:
        window = by_display.get(int(number), {})
        lines.append(
            _detail_line_for_window(
                int(number),
                window,
                _snapshot_row_for_window(window, document),
            )
        )
    text = "\n".join(lines) + ("\n" if lines else "")
    print(text)
    return text


def published_window_is_in_progress(row: Mapping[str, Any]) -> bool:
    """Return whether one published window is still a wait target.

    Parameters: row - one published CLI window row.

    Returns: False when the row explicitly says the window is not in progress.
    """
    print(f"row={row}")
    if "in_progress" in row and row.get("in_progress") is not None:
        result = bool(row.get("in_progress"))
        print(result)
        return result
    print(True)
    return True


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
SUCCESS_DELAY_SECONDS = 5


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
    delay_sleep: Any = time.sleep,
) -> int:
    """Wait until the selected CLI instances are recorded done.

    Parameters: selection - parsed id list, all, or workspace range, or None
        when the selector is unsupported; state_dir - tracker state directory;
        env_file - optional env file override; poll_seconds - delay between
        env reads; sleep - sleeper used between reads; delay_sleep - sleeper
        used for the five-second pause after success.

    Returns: 0 when every snapshotted instance is recorded done, otherwise 1.
    """
    print(
        f"selection={selection} state_dir={state_dir} env_file={env_file} "
        f"poll_seconds={poll_seconds} sleep={sleep} delay_sleep={delay_sleep}"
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
            delay_sleep(SUCCESS_DELAY_SECONDS)
            print(0)
            return 0
        sleep(poll_seconds)
