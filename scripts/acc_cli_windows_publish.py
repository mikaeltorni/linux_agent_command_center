"""scripts/acc_cli_windows.py — publish slice.
"""
from __future__ import annotations


import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from acc_window_index import window_index_path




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
