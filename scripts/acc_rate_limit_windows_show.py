"""scripts/acc_rate_limit_windows.py — show slice.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call




@log_call(logger)
def show_hidden(
    *,
    when_ready: bool = False,
    root: Path | None = None,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[HiddenWindow]:
    """Bring hidden agent terminals back and tile them.

    Restored entries leave the ledger even when their window has since been
    closed, so a dead window is never retried forever. Entries that stay hidden
    keep their recorded reset.

    Args:
        when_ready: Restore only windows whose limit is over (the watcher's
            mode). ``False`` restores everything the ledger holds, which is
            what a human pressing the hotkey asks for.
        root: Optional tracker state directory override.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override (tests).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The ledger entries that were taken out of hiding.
    """
    records = read_hidden_state(root)
    if not records:
        return []
    if when_ready:
        selected, remaining = restorable_windows(records, status=status, now=now)
    else:
        selected, remaining = list(records), []
    if not selected:
        return []
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    restored: list[str] = []
    if xdotool:
        for record in selected:
            if _restore_window(record.window_id, xdotool=xdotool, run=run):
                restored.append(record.window_id)
    else:
        logger.warning("window restore unavailable xdotool=%s", bool(xdotool))
    tile_windows(restored, which=which, run=run)
    write_hidden_state(remaining, root)
    logger.info(
        "rate-limited windows restored restored=%s selected=%s still_hidden=%s",
        len(restored),
        len(selected),
        len(remaining),
    )
    return selected


def watch_interval() -> float:
    """Return the watcher poll interval, honoring its environment override."""
    raw = os.environ.get(WATCH_INTERVAL_ENV, "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_WATCH_INTERVAL
    return value if value > 0 else DEFAULT_WATCH_INTERVAL
