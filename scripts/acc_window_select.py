#!/usr/bin/env python3
"""Focus the numbered ACC agent terminal of the current workspace.

This is the console entry point behind the ``Ctrl+Super+<number>`` shortcuts:
each agent terminal carries the workspace number the outline helper painted in
its top-left box, and pressing that number gives the terminal keyboard focus —
the same result as clicking into it, without reaching for the mouse. The
``Shift`` variants of the same keys address terminals 11–20.

The same entry point also walks that grid: ``--move left|right|up|down`` is
behind the ``Ctrl+Super+<arrow>`` shortcuts and moves the selection one step
from the terminal that currently has focus — on ``5`` of a ``1 2 3`` / ``4 5 6``
workspace, left selects ``4`` and up selects ``2``. Selecting means focusing,
exactly like clicking into the terminal to type in it.

Nothing is re-derived here. The helper publishes its live numbering (see
:mod:`acc_window_index`) and this CLI resolves the pressed number against that
file, so the window that gets focus is always the one whose badge was pressed.
``Super+Above_Tab`` (Super+§ on Nordic keyboards) selects a finished task whose result has not been viewed,
using the taskbar's completion acknowledgements. It clears the current workspace
in badge-number order, then moves to the next workspace with unread tasks,
wrapping after the last workspace. Activation gives the terminal keyboard focus
so the operator can enter another prompt.

The arrow steps run on the published boxes through the shared grid rule in
:mod:`acc_window_grid`, so keyboard movement matches the badges on screen.

Usage:
    acc_window_select.py <number>     # focus window <number> of this workspace
    acc_window_select.py --note-id <id>  # focus the terminal for one exact agent
    acc_window_select.py --move left  # step the selection to the left neighbour
    acc_window_select.py --next-unviewed  # focus a finished unopened task
    acc_window_select.py --list       # print the published numbering (debug)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence

from acc_logging_utils import get_logger, log_call
from acc_unviewed_tasks import next_unviewed_task, remember_viewed_task, unviewed_tasks
from acc_window_grid import DIRECTIONS, GridWindow, neighbor_key
from acc_window_index import (
    IndexedWindow,
    read_window_index,
    select_window_note_id,
    select_window_number,
)

LOGGER_NAME = "acc_window_select"
logger = get_logger(LOGGER_NAME)

# Highest addressable badge: 1–10 on the plain keys, 11–20 with Shift. The
# operator asked to stop at 20 — beyond that a number hotkey is slower than
# looking at the screen.
MAX_WINDOW_NUMBER = 20


@log_call(logger)
def current_desktop(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int | None:
    """Return the 0-based virtual desktop being viewed, or None.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The desktop number, or None when ``xdotool`` is missing or silent.
    """
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot read the current workspace")
        return None
    try:
        result = run(
            [xdotool, "get_desktop"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("current workspace read failed error=%s", exc)
        return None
    if result.returncode != 0:
        logger.warning("current workspace read rejected status=%s", result.returncode)
        return None
    try:
        return int((result.stdout or "").strip())
    except ValueError:
        return None


@log_call(logger)
def focus_window(
    window: IndexedWindow,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Give one published terminal the keyboard focus.

    ``windowactivate --sync`` raises the window and waits until the Shell has
    actually focused it, so a following keystroke lands in that terminal.

    Args:
        window: The terminal resolved from the pressed number.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        True when the window was activated.
    """
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot focus window number=%d", window.number)
        return False
    try:
        result = run(
            [xdotool, "windowactivate", "--sync", str(window.x11_id)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning(
            "focus failed number=%d window=%s error=%s",
            window.number,
            window.x11_id,
            exc,
        )
        return False
    if result.returncode != 0:
        logger.warning(
            "focus rejected number=%d window=%s status=%s",
            window.number,
            window.x11_id,
            result.returncode,
        )
        return False
    logger.info(
        "focused agent terminal number=%d window=%s note=%s",
        window.number,
        window.x11_id,
        window.note_id,
    )
    return True


@log_call(logger)
def move_pointer_to_window_center(
    window: IndexedWindow,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Move the pointer to the center of one published window.

    Args:
        window: The published terminal whose center should receive the pointer.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        True when ``xdotool`` moved the pointer, False on invalid geometry or
        when the command is unavailable or fails.
    """
    if window.width <= 0 or window.height <= 0:
        logger.warning(
            "cannot center pointer on window with invalid geometry number=%d "
            "window=%s width=%d height=%d",
            window.number,
            window.x11_id,
            window.width,
            window.height,
        )
        return False
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning(
            "xdotool unavailable; cannot center pointer on window number=%d",
            window.number,
        )
        return False
    x = window.x + window.width // 2
    y = window.y + window.height // 2
    try:
        result = run(
            [xdotool, "mousemove", "--sync", str(x), str(y)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning(
            "pointer move failed number=%d window=%s error=%s",
            window.number,
            window.x11_id,
            exc,
        )
        return False
    if result.returncode != 0:
        logger.warning(
            "pointer move rejected number=%d window=%s status=%s",
            window.number,
            window.x11_id,
            result.returncode,
        )
        return False
    logger.info(
        "moved pointer to window center number=%d window=%s x=%d y=%d",
        window.number,
        window.x11_id,
        x,
        y,
    )
    return True


@log_call(logger)
def active_window_id(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int | None:
    """Return the X11 id of the window that currently holds the selection.

    The "selection" is simply the focused window, the same state a mouse click
    would set, so an arrow step always continues from where the operator is.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The focused window id, or None when nothing is focused or ``xdotool``
        is unavailable.
    """
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot read the focused window")
        return None
    try:
        result = run(
            [xdotool, "getactivewindow"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("focused window read failed error=%s", exc)
        return None
    if result.returncode != 0:
        logger.info("no focused window reported status=%s", result.returncode)
        return None
    try:
        return int((result.stdout or "").strip())
    except ValueError:
        return None


def grid_windows_from_index(windows: Sequence[IndexedWindow]) -> list[GridWindow]:
    """Convert published terminals into grid windows keyed by X11 id.

    Each window carries its published badge number as the grid tie-break, so
    terminals stacked on the exact same box are walked in the order their
    badges show instead of in X11-id order.

    Args:
        windows: Published terminals (see :func:`read_window_index`).

    Returns:
        One :class:`GridWindow` per terminal that has a usable X11 id.
    """
    return [
        GridWindow(
            key=str(window.x11_id),
            desktop=window.desktop,
            x=window.x,
            y=window.y,
            width=window.width,
            height=window.height,
            monitor=window.monitor,
            order=window.number,
        )
        for window in windows
        if window.x11_id
    ]


def select_direction(
    windows: Sequence[IndexedWindow],
    direction: str,
    active_id: int | None,
    desktop: int | None,
) -> IndexedWindow | None:
    """Return the terminal one arrow step from the currently focused one.

    When the focused window is not one of the published agent terminals (the
    operator was in a browser, an editor, or nothing at all), the arrow enters
    the grid at window 1 of the current workspace instead of doing nothing.

    Args:
        windows: Published terminals (see :func:`read_window_index`).
        direction: One of :data:`acc_window_grid.DIRECTIONS`.
        active_id: X11 id of the focused window, or None when unknown.
        desktop: Currently viewed virtual desktop, used only for that entry.

    Returns:
        The terminal to focus, or None when the step leaves the grid.
    """
    by_id = {window.x11_id: window for window in windows if window.x11_id}
    current = by_id.get(active_id) if active_id else None
    if current is None:
        logger.info(
            "selection is outside the agent terminals; entering at window 1 "
            "workspace=%s",
            desktop,
        )
        return select_window_number(windows, 1, desktop)
    target = neighbor_key(
        grid_windows_from_index(windows), str(current.x11_id), direction
    )
    if target is None:
        logger.info(
            "no agent terminal %s of number=%d workspace=%s",
            direction,
            current.number,
            current.desktop,
        )
        return None
    return by_id.get(int(target))


def _window_number(raw: str) -> int:
    """Parse and range-check one badge number argument.

    Args:
        raw: The CLI token.

    Returns:
        The number as an int.

    Raises:
        argparse.ArgumentTypeError: When it is not 1..:data:`MAX_WINDOW_NUMBER`.
    """
    try:
        number = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a window number: {raw!r}") from exc
    if not 1 <= number <= MAX_WINDOW_NUMBER:
        raise argparse.ArgumentTypeError(
            f"window number out of range (1..{MAX_WINDOW_NUMBER}): {number}"
        )
    return number


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI parser for the number-focus entry point."""
    parser = argparse.ArgumentParser(
        prog="acc-window-select",
        description="Focus the numbered ACC agent terminal of this workspace.",
    )
    parser.add_argument(
        "number",
        nargs="?",
        type=_window_number,
        help=f"badge number to focus (1..{MAX_WINDOW_NUMBER})",
    )
    parser.add_argument(
        "--move",
        choices=DIRECTIONS,
        help="move the selection one step from the focused terminal",
    )
    parser.add_argument(
        "--note-id",
        help="focus the published terminal linked to this exact ACC note id",
    )
    parser.add_argument(
        "--next-unviewed",
        action="store_true",
        help="focus the next finished, unopened task, clearing this workspace first",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="print the published numbering (number, window id, workspace)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Focus the requested terminal, or list what is currently numbered.

    Thin wrapper delegating to _main_impl.
    Parameters: argv, which, run.
    Returns: the _main_impl result.
    """
    print(f"argv={argv}, which={which}, run={run}", file=sys.stderr)
    _result = _main_impl(argv, which=which, run=run)
    print(_result, file=sys.stderr)
    return _result

def _main_impl(
    argv: Sequence[str] | None = None,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Focus the requested terminal, or list what is currently numbered.

    Args:
        argv: Command line arguments (defaults to ``sys.argv[1:]``).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        Process exit status: 0 on success, 1 when the number is not on screen,
        the step leaves the grid, no unread completion remains, or the window
        could not be focused, 2 on a
        usage error.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if sum((args.number is not None, bool(args.move), bool(args.note_id), args.next_unviewed, args.list)) > 1:
        parser.error(
            "give only one of a window number, --move, --note-id, "
            "--next-unviewed, --list"
        )
    windows = read_window_index()
    if args.list:
        for window in sorted(windows, key=lambda item: (item.desktop or 0, item.number)):
            # Documented machine-readable output: keep it on stdout.
            print(f"{window.number}\t{window.x11_id}\t{window.desktop}\t{window.note_id}")
        return 0
    if args.move is None and args.number is None and not args.note_id and not args.next_unviewed:
        parser.error(
            "a window number, --move <direction>, --note-id <id>, "
            "or --next-unviewed is required"
        )
    if not windows:
        logger.warning("no published window numbering; is the outline helper running?")
        return 1
    if args.note_id:
        window = select_window_note_id(windows, args.note_id)
        if window is None:
            logger.warning("no published agent terminal matches note_id=%s", args.note_id)
            return 1
        if not focus_window(window, which=which, run=run):
            return 1
        return 0 if move_pointer_to_window_center(window, which=which, run=run) else 1
    desktop = current_desktop(which=which, run=run)
    if args.next_unviewed:
        if desktop is None:
            logger.warning("cannot cycle without a known current workspace")
            return 1
        active_id = active_window_id(which=which, run=run)
        # Desktop/overview focus can have no X11 application window. The
        # published unread queue still tells us which terminal to enter.
        tasks = unviewed_tasks(windows, active_id)
        task = next_unviewed_task(tasks, desktop)
        if task is None:
            logger.info("no unviewed completed tasks on any workspace")
            return 1
        logger.info(
            "next unviewed task from_workspace=%s to_workspace=%s number=%s",
            desktop, task.window.desktop, task.window.number,
        )
        if not focus_window(task.window, which=which, run=run):
            return 1
        if not move_pointer_to_window_center(task.window, which=which, run=run):
            return 1
        remember_viewed_task(task)
        return 0
    if args.move:
        window = select_direction(
            windows, args.move, active_window_id(which=which, run=run), desktop
        )
    else:
        window = select_window_number(windows, args.number, desktop)
        if window is None:
            logger.info(
                "no agent terminal numbered %d on workspace %s", args.number, desktop
            )
    if window is None:
        return 1
    return 0 if focus_window(window, which=which, run=run) else 1


if __name__ == "__main__":  # pragma: no cover - console entry point
    sys.exit(main())
