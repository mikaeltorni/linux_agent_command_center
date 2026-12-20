"""scripts/acc_rate_limit_windows.py — main slice.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Mapping, Sequence




def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point.

    Args:
        argv: Optional argument vector override (tests).

    Returns:
        Process exit status.
    """
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    return handler(args)
