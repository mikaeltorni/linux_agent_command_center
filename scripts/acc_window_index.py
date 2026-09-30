#!/usr/bin/env python3
"""Published per-workspace numbering of the outlined ACC agent terminals.

The X11 outline helper owns the live numbers: it re-derives them from real
geometry on every placement poll and paints each one in the small box at its
terminal's top-left corner. This module is how that live numbering leaves the
helper process. The helper publishes the current map to one small state file
whenever it changes, and short-lived consumers — the ``Ctrl+Super+N`` focus
hotkeys — read it back.

Publishing beats re-deriving: a second enumeration could see a slightly
different window set (a terminal without an outline, a window that appeared
between two polls) and would then focus a different terminal than the badge the
operator is looking at. One writer, one file, one truth.

Components:
    - :class:`IndexedWindow`: one published terminal (number, X11 id,
      workspace, on-screen box).
    - :func:`window_index_path`: the state-file location.
    - :func:`publish_window_index`: atomic best-effort write.
    - :func:`read_window_index`: tolerant read (missing/corrupt file → empty).
    - :func:`select_window_number`: resolve "window N of this workspace".

Stdlib only and free of ACC imports, so the system-Python X11 helper, the
hotkey CLI, and unit tests all share it.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

WINDOW_INDEX_FILENAME = "outline_window_index.json"


@dataclass(frozen=True)
class IndexedWindow:
    """One numbered agent terminal as the outline helper last saw it.

    Attributes:
        note_id: In-progress note id the outline frame belongs to.
        number: 1-based row-major position inside ``desktop``.
        x11_id: X11 window id of the terminal (0 when unknown).
        desktop: 0-based virtual desktop, or None when X11 did not answer.
        x: Left edge in root coordinates.
        y: Top edge in root coordinates.
        width: Window width in pixels.
        height: Window height in pixels.
        monitor: 0-based rank of the head the terminal sits on, in layout
            order, or None when the helper could not read the layout. The
            arrow hotkeys reuse it so they walk the same per-monitor grid the
            numbering was built from.
    """

    note_id: str
    number: int
    x11_id: int
    desktop: int | None
    x: int
    y: int
    width: int
    height: int
    monitor: int | None = None


#: Fields a published row may omit. An index written by an older helper (or by
#: a helper running without Xinerama) is still perfectly usable, so the reader
#: must not drop those rows.
OPTIONAL_FIELDS = frozenset({"monitor"})


def window_index_path(state_dir: Path | None = None) -> Path:
    """Return the published index file path.

    Args:
        state_dir: Optional state root override (tests, alternate homes).

    Returns:
        ``<state dir>/outline_window_index.json``. The state root follows the
        tracker's own precedence: ``AGENT_COMMAND_CENTER_STATE_DIR``, then
        ``CODEX_AGENT_TRACKER_STATE_DIR``, then
        ``~/.local/state/codex-agent-tracker``.
    """
    if state_dir is not None:
        return Path(state_dir) / WINDOW_INDEX_FILENAME
    root = (
        os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR")
        or os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
        or ""
    ).strip()
    base = Path(root) if root else Path.home() / ".local/state/codex-agent-tracker"
    return base / WINDOW_INDEX_FILENAME


def publish_window_index(
    windows: Iterable[IndexedWindow], path: Path | None = None
) -> bool:
    """Write the current numbering atomically.

    A reader must never observe a half-written file, so the JSON is written to
    a temporary file in the same directory and renamed over the target.

    Args:
        windows: The numbered terminals to publish.
        path: Optional target override; defaults to :func:`window_index_path`.

    Returns:
        True when the file was replaced, False when the write failed (the
        publisher is best-effort and never breaks the poll that calls it).
    """
    target = Path(path) if path is not None else window_index_path()
    payload = {
        "windows": [
            {
                "note_id": window.note_id,
                "number": int(window.number),
                "x11_id": int(window.x11_id),
                "desktop": window.desktop,
                "x": int(window.x),
                "y": int(window.y),
                "width": int(window.width),
                "height": int(window.height),
                "monitor": window.monitor,
            }
            for window in windows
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
        return False
    return True


def read_window_index(path: Path | None = None) -> list[IndexedWindow]:
    """Read the published numbering.

    Args:
        path: Optional source override; defaults to :func:`window_index_path`.

    Returns:
        The published terminals, or an empty list when the file is missing,
        unreadable, or malformed — a stale hotkey press must fail quietly
        rather than raise at the user.
    """
    source = Path(path) if path is not None else window_index_path()
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = raw.get("windows") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return []
    required = {field.name for field in fields(IndexedWindow)} - OPTIONAL_FIELDS
    windows: list[IndexedWindow] = []
    for row in rows:
        if not isinstance(row, dict) or not required.issubset(row):
            continue
        desktop = row["desktop"]
        monitor = row.get("monitor")
        try:
            windows.append(
                IndexedWindow(
                    note_id=str(row["note_id"]),
                    number=int(row["number"]),
                    x11_id=int(row["x11_id"]),
                    desktop=None if desktop is None else int(desktop),
                    x=int(row["x"]),
                    y=int(row["y"]),
                    width=int(row["width"]),
                    height=int(row["height"]),
                    monitor=None if monitor is None else int(monitor),
                )
            )
        except (TypeError, ValueError):
            continue
    return windows


def select_window_number(
    windows: Sequence[IndexedWindow], number: int, desktop: int | None
) -> IndexedWindow | None:
    """Return the terminal numbered ``number`` on ``desktop``.

    Numbers restart at 1 on every workspace, so the workspace is part of the
    lookup: pressing the hotkey acts on the terminals currently in front of the
    operator, never on an identically numbered window on another desktop.

    Args:
        windows: Published terminals (see :func:`read_window_index`).
        number: 1-based badge number that was pressed.
        desktop: Currently viewed virtual desktop, or None when unknown (then
            the number is matched regardless of workspace).

    Returns:
        The matching terminal, or None when that number is not on screen.
    """
    for window in windows:
        if window.number != number or not window.x11_id:
            continue
        if desktop is None or window.desktop is None or window.desktop == desktop:
            return window
    return None


def select_window_note_id(
    windows: Sequence[IndexedWindow], note_id: str
) -> IndexedWindow | None:
    """Return the published terminal linked to one exact agent note.

    Unlike badge numbers, note ids are unique across workspaces and can be
    supplied by the status menu without consulting the currently visible one.

    Args:
        windows: Published terminals (see :func:`read_window_index`).
        note_id: Exact ACC note id to select.

    Returns:
        The first matching terminal with a usable X11 id, or None.
    """
    for window in windows:
        if window.note_id == note_id and window.x11_id:
            return window
    return None
