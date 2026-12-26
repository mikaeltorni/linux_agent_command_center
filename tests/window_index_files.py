"""Write the window numbers that the outline helper publishes, as test input."""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import NamedTuple

import acc_native
from acc_logging_utils import get_logger


@dataclass(frozen=True)
class IndexedWindow:
    """One numbered terminal window."""

    note_id: str
    number: int
    x11_id: int
    desktop: int | None
    x: int
    y: int
    width: int
    height: int
    monitor: int | None = None


def publish_window_index(windows: Iterable[IndexedWindow], path: Path) -> bool:
    """Replace the published windows.

    Parameters: windows - windows to publish; path - file to write.
    Returns: True.
    """
    print(f"path={path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"windows": [asdict(window) for window in windows]}), encoding="utf-8")
    print(True)
    return True


class MonitorRect(NamedTuple):
    """Monitor area in desktop pixels."""

    x: int
    y: int
    width: int
    height: int


def number_windows(
    samples: Mapping[str, tuple[int | None, tuple[int, int, int, int] | None]], monitors: Sequence[MonitorRect],
) -> dict[str, list[int]]:
    """Number terminals with the native library, as the outline helper does.

    Parameters: samples - desktop and box by terminal; monitors - monitor areas.
    Returns: number and monitor rank by terminal.
    """
    print(f"samples={samples} monitors={monitors}")
    windows = [(key, desktop, box) for key, (desktop, box) in samples.items() if box is not None]
    result = acc_native.call(get_logger("tests"), "number_windows", windows=windows, monitors=list(monitors))
    print(result)
    return result
