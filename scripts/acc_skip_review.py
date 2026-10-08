#!/usr/bin/env python3
"""Acknowledge the next unread ACC task without opening or moving its terminal."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence

from acc_unviewed_tasks import (
    next_unviewed_task,
    remember_viewed_task,
    unviewed_tasks,
)
from acc_window_index import read_window_index
from acc_window_select import active_window_id, current_desktop


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """Validate the no-operand skip-review command.

    Parameters: argv - optional command-line words, or None to read process arguments.

    Returns: the parsed empty argument namespace.
    """
    print(f"argv={argv!r}")
    parser = argparse.ArgumentParser(
        prog="acc-skip-review",
        description="Skip review of the next unread completed ACC task.",
    )
    result = parser.parse_args(argv)
    print(result)
    return result


def _skip_next_task_review(
    *,
    which: Callable[[str], str | None],
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> int:
    """Mark the next unread completion as reviewed without focusing it.

    Parameters: which - executable lookup for the active-window probe; run -
    subprocess runner passed to the active-window probe.

    Returns: 0 when an unread task is acknowledged, otherwise 1.
    """
    print(f"which={which!r} run={run!r}")
    windows = read_window_index()
    if not windows:
        print(1)
        return 1
    desktop = current_desktop(which=which, run=run)
    if desktop is None:
        print(1)
        return 1
    active_id = active_window_id(which=which, run=run)
    tasks = unviewed_tasks(windows, active_id)
    task = next_unviewed_task(tasks, desktop)
    if task is None:
        print(1)
        return 1
    result = 0 if remember_viewed_task(task) else 1
    print(result)
    return result


def main(
    argv: Sequence[str] | None = None,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Run the no-operand shortcut action for the next unread completion.

    Parameters: argv - optional command-line words; which - executable lookup;
    run - subprocess runner used to read the focused window.

    Returns: process status 0 after an acknowledgement, 1 when no unread task
    is available, or argparse's status 2 for unexpected arguments.
    """
    print(f"argv={argv!r} which={which!r} run={run!r}")
    _parse_arguments(argv)
    result = _skip_next_task_review(which=which, run=run)
    print(result)
    return result


if __name__ == "__main__":
    sys.exit(main())
