"""scripts/acc_rate_limit_windows.py — state slice.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from tracker_sessions import list_sessions, state_dir




def hidden_state_path(root: Path | None = None) -> Path:
    """Return the restore ledger path.

    Args:
        root: Optional tracker state directory override (tests).

    Returns:
        Path to the JSON document listing currently hidden agent windows.
    """
    return (root or state_dir()) / HIDDEN_STATE_NAME


def read_hidden_state(root: Path | None = None) -> list[HiddenWindow]:
    """Return the windows this tool has hidden and not yet restored.

    A missing or corrupt ledger is treated as "nothing hidden" so a damaged
    file can never block the hotkey; the parse failure is logged instead.

    Args:
        root: Optional tracker state directory override (tests).

    Returns:
        Ledger records in the order they were written.
    """
    path = hidden_state_path(root)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("hidden window ledger unreadable path=%s: %s", path, exc)
        return []
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("hidden window ledger corrupt path=%s: %s", path, exc)
        return []
    rows = document.get("hidden") if isinstance(document, Mapping) else None
    records: list[HiddenWindow] = []
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        record = HiddenWindow.from_payload(row)
        if record is not None:
            records.append(record)
    return records


@log_call(logger)
def write_hidden_state(
    records: Sequence[HiddenWindow], root: Path | None = None
) -> Path:
    """Replace the restore ledger with ``records``.

    The document is written to a sibling temporary file and renamed so a
    concurrent reader never observes a half-written ledger.

    Args:
        records: Windows currently hidden by this tool.
        root: Optional tracker state directory override (tests).

    Returns:
        The ledger path that was written.
    """
    path = hidden_state_path(root)
    payload = {"hidden": [record.as_payload() for record in records]}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    logger.info("hidden window ledger updated path=%s count=%d", path, len(records))
    return path
