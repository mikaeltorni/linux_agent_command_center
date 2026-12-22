"""scripts/acc_workspace_placement.py — main slice.
"""
from __future__ import annotations


import argparse
from collections.abc import Iterable, Mapping, Sequence




def main(argv: Sequence[str] | None = None) -> int:
    """Run one detached placement for a spawned terminal or a known window.

    ``--pid`` places every window a freshly spawned terminal maps; ``--window``
    places the single already-mapped window an in-place launch runs inside.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        ``0`` when at least one window was placed, otherwise ``1``.
    """
    parser = argparse.ArgumentParser(
        description="Place a spawned terminal on its project workspace."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--pid", type=int, default=None, help="Terminal process id.")
    target.add_argument(
        "--window", default=None, help="X11 window id of an in-place launch."
    )
    parser.add_argument("--workspace", type=int, default=None, help="1-based workspace.")
    parser.add_argument("--monitor", type=int, default=None, help="1-based monitor.")
    parser.add_argument(
        "--tile", choices=TILE_MODES, default=None, help="Half-screen tile mode."
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.window:
        placed = place_terminal_window(
            args.window,
            workspace=args.workspace,
            monitor=args.monitor,
            tile=args.tile,
        )
    else:
        placed = place_terminal_process(
            args.pid,
            workspace=args.workspace,
            monitor=args.monitor,
            tile=args.tile,
        )
    return 0 if placed else 1
