"""scripts/acc_rate_limit_windows.py — hide_restore slice.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_workspace_placement import call_window_hotkey_method, tile_half_method
from rate_limit_timer import RateLimitTimer, read_status, timer_for_kind




@log_call(logger)
def hide_rate_limited(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    windows: Sequence[AgentWindow] | None = None,
) -> list[HiddenWindow]:
    """Minimize every rate-limited agent terminal and record the restore ledger.

    Already-hidden windows stay in the ledger with their original deadline, so
    pressing the hotkey twice never loses a pending restore. Windows that have
    since closed are dropped.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override.
        root: Optional tracker state directory override (tests).
        windows: Optional pre-discovered terminals (tests).

    Returns:
        The full ledger after this call: newly hidden windows plus the ones
        still waiting from an earlier press.
    """
    moment = time.time() if now is None else float(now)
    candidates = (
        list(windows)
        if windows is not None
        else discover_agent_windows(which=which, run=run)
    )
    blocked = rate_limited_windows(candidates, status=status, now=moment)
    if not blocked:
        logger.info("no rate-limited agent windows to hide")
        return read_hidden_state(root)
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot hide rate-limited windows")
        return read_hidden_state(root)
    existing = {record.tmux_name: record for record in read_hidden_state(root)}
    live_sessions = {window.tmux_name for window in candidates}
    ledger: dict[str, HiddenWindow] = {
        name: record for name, record in existing.items() if name in live_sessions
    }
    for window, timer in blocked:
        if window.tmux_name in ledger:
            continue
        if not _minimize_window(window.window_id, xdotool=xdotool, run=run):
            continue
        ledger[window.tmux_name] = HiddenWindow(
            window_id=window.window_id,
            tmux_name=window.tmux_name,
            kind=window.kind,
            codex_instance=window.codex_instance,
            deadline=int(timer.deadline),
            hidden_at=moment,
        )
        logger.info(
            "hid rate-limited terminal session=%s kind=%s window=%s deadline=%d",
            window.tmux_name,
            window.kind,
            window.window_id,
            int(timer.deadline),
        )
    records = list(ledger.values())
    write_hidden_state(records, root)
    return records


@log_call(logger)
def restorable_windows(
    records: Sequence[HiddenWindow],
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> tuple[list[HiddenWindow], list[HiddenWindow]]:
    """Split the ledger into windows whose limit is over and ones still waiting.

    The recorded deadline alone is not trusted: a harness can regain budget
    early, and a poller can extend the reset while the window is hidden. So the
    live poller document decides, and the recorded deadline only acts as a
    backstop that releases a window when the poller has gone stale.

    Args:
        records: Ledger entries to classify.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override (tests).

    Returns:
        ``(ready, waiting)`` ledger entries, preserving the ledger order.
    """
    moment = time.time() if now is None else float(now)
    document = read_status() if status is None else status
    ready: list[HiddenWindow] = []
    waiting: list[HiddenWindow] = []
    # One poller lookup per account, matching :func:`rate_limited_windows`.
    by_account: dict[tuple[str, str], RateLimitTimer | None] = {}
    for record in records:
        key = (record.kind, record.codex_instance)
        if key not in by_account:
            by_account[key] = (
                timer_for_kind(
                    record.kind,
                    instance=record.codex_instance,
                    status=document,
                    now=moment,
                )
                if document
                else None
            )
        timer = by_account[key]
        if timer is None or not timer.exhausted:
            # No live block for this harness: the limit window is over.
            ready.append(record)
            continue
        live_deadline = float(timer.deadline or 0.0)
        if live_deadline and moment >= live_deadline:
            # The poller still reports a block but its own reset has passed;
            # release the window rather than stranding it behind a stale read.
            ready.append(record)
            continue
        waiting.append(record)
    logger.info(
        "rate-limited restore check ready=%s waiting=%s",
        len(ready),
        len(waiting),
    )
    return ready, waiting


def _restore_window(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Unminimize one window and give it focus.

    ``windowmap`` deiconifies the window and ``windowactivate --sync`` waits
    until the Shell has actually raised it, so the tile hotkey that follows
    acts on a mapped window instead of an icon.

    Args:
        window_id: X11 window id to restore.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when the window was restored.
    """
    try:
        run([xdotool, "windowmap", window_id], check=False, capture_output=True, text=True)
        result = run(
            [xdotool, "windowactivate", "--sync", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("window restore failed window=%s error=%s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning(
            "window restore rejected window=%s status=%s",
            window_id,
            result.returncode,
        )
        return False
    return True


@log_call(logger)
def tile_windows(
    window_ids: Sequence[str],
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Lay restored terminals out over the half-screen tile slots.

    Routes through the same MonitorWindowHotkeys extension call ACC's launcher
    placement uses, so a restored terminal tiles exactly like a freshly placed
    one. Windows are assigned :data:`TILE_CYCLE` slots in order.

    Args:
        window_ids: Restored window ids, in the order they should be tiled.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The number of windows that accepted a tile request.
    """
    if not window_ids:
        return 0
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    gdbus = executable_lookup("gdbus")
    if not xdotool or not gdbus:
        logger.warning(
            "window tiling unavailable xdotool=%s gdbus=%s",
            bool(xdotool),
            bool(gdbus),
        )
        return 0
    tiled = 0
    for index, window_id in enumerate(window_ids):
        method = tile_half_method(TILE_CYCLE[index % len(TILE_CYCLE)])
        if not method:
            continue
        if call_window_hotkey_method(
            window_id, method, xdotool=xdotool, gdbus=gdbus, run=run
        ):
            tiled += 1
    logger.info("restored windows tiled tiled=%s of=%s", tiled, len(window_ids))
    return tiled
