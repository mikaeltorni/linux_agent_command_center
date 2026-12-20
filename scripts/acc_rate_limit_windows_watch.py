"""scripts/acc_rate_limit_windows.py — watch slice.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from tracker_sessions import list_sessions, state_dir




@log_call(logger)
def watch_until_restored(
    *,
    root: Path | None = None,
    interval: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    max_rounds: int | None = None,
) -> int:
    """Restore hidden terminals as their limits expire, then exit.

    Runs detached after a ``hide`` so the windows come back tiled on their own
    when the reset lands. The loop ends as soon as the ledger is empty, which
    also means a manual ``show`` retires the watcher.

    Args:
        root: Optional tracker state directory override.
        interval: Seconds between checks (defaults to :func:`watch_interval`).
        sleep: Injectable sleep (tests).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        max_rounds: Optional round cap (tests); ``None`` waits indefinitely.

    Returns:
        The number of windows the watcher restored.
    """
    wait = watch_interval() if interval is None else interval
    restored = 0
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        if not read_hidden_state(root):
            break
        released = show_hidden(when_ready=True, root=root, which=which, run=run)
        restored += len(released)
        if not read_hidden_state(root):
            break
        sleep(wait)
    logger.info("rate-limit watcher finished restored=%s rounds=%s", restored, rounds)
    return restored


def watch_pid_path(root: Path | None = None) -> Path:
    """Return the pid file guarding against duplicate detached watchers."""
    return (root or state_dir()) / WATCH_PID_NAME


def watcher_running(root: Path | None = None) -> bool:
    """Report whether a detached watcher recorded in the pid file is alive."""
    path = watch_pid_path(root)
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


@log_call(logger)
def spawn_watcher(
    *,
    root: Path | None = None,
    popen: Callable[..., Any] = subprocess.Popen,
) -> bool:
    """Start the detached watcher unless one is already running.

    Args:
        root: Optional tracker state directory override.
        popen: Injectable process spawner (tests).

    Returns:
        ``True`` when a new watcher was started.
    """
    if watcher_running(root):
        logger.info("rate-limit watcher already running")
        return False
    command = [sys.executable, str(Path(__file__).resolve())]
    if root is not None:
        command += ["--state-root", str(root)]
    command.append("watch")
    try:
        child = popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("rate-limit watcher spawn failed error=%s", exc)
        return False
    path = watch_pid_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{child.pid}\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("rate-limit watcher pid file unwritable error=%s", exc)
    logger.info("rate-limit watcher started pid=%s", child.pid)
    return True
