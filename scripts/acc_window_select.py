#!/usr/bin/env python3
"""Focus the numbered ACC agent terminal of the current workspace.

This is the console entry point behind the ``Ctrl+Super+<number>`` shortcuts:
each agent terminal carries the workspace number the outline helper painted in
its top-left box, and pressing that number gives the terminal keyboard focus —
the same result as clicking into it, without reaching for the mouse. The
``Shift`` variants of the same keys address terminals 11–20.

Nothing is re-derived here. The helper publishes its live numbering (see
:mod:`acc_window_index`) and this CLI resolves the pressed number against that
file, so the window that gets focus is always the one whose badge was pressed.

Usage:
    acc_window_select.py <number>   # focus window <number> of this workspace
    acc_window_select.py --list     # print the published numbering (debug)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence

from acc_logging_utils import get_logger, log_call
from acc_window_index import IndexedWindow, read_window_index, select_window_number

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

    Args:
        argv: Command line arguments (defaults to ``sys.argv[1:]``).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        Process exit status: 0 on success, 1 when the number is not on screen
        or the window could not be focused, 2 on a usage error.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    windows = read_window_index()
    if args.list:
        for window in sorted(windows, key=lambda item: (item.desktop or 0, item.number)):
            # Documented machine-readable output: keep it on stdout.
            print(f"{window.number}\t{window.x11_id}\t{window.desktop}\t{window.note_id}")
        return 0
    if args.number is None:
        parser.error("a window number is required")
    if not windows:
        logger.warning("no published window numbering; is the outline helper running?")
        return 1
    desktop = current_desktop(which=which, run=run)
    window = select_window_number(windows, args.number, desktop)
    if window is None:
        logger.info(
            "no agent terminal numbered %d on workspace %s", args.number, desktop
        )
        return 1
    return 0 if focus_window(window, which=which, run=run) else 1


if __name__ == "__main__":  # pragma: no cover - console entry point
    sys.exit(main())
