"""scripts/acc_rate_limit_windows.py — commands slice.
"""
from __future__ import annotations


import argparse
from pathlib import Path




def _command_hide(args: argparse.Namespace) -> int:
    """Run the ``hide`` subcommand and report how many terminals were hidden."""
    before = {record.tmux_name for record in read_hidden_state(args.state_root)}
    records = hide_rate_limited(root=args.state_root)
    added = [record for record in records if record.tmux_name not in before]
    if records:
        spawn_watcher(root=args.state_root)
    print(f"hidden={len(added)}")
    print(f"waiting={len(records)}")
    return 0


def _command_show(args: argparse.Namespace) -> int:
    """Run the ``show`` subcommand and report how many terminals came back."""
    restored = show_hidden(when_ready=args.when_ready, root=args.state_root)
    remaining = read_hidden_state(args.state_root)
    print(f"restored={len(restored)}")
    print(f"waiting={len(remaining)}")
    return 0


def _command_watch(args: argparse.Namespace) -> int:
    """Run the ``watch`` subcommand until every hidden terminal is restored."""
    restored = watch_until_restored(root=args.state_root)
    print(f"restored={restored}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the console argument parser for this module."""
    parser = argparse.ArgumentParser(
        prog="acc-rate-limit-windows",
        description=(
            "Hide ACC agent terminals whose harness is rate limited and bring "
            "them back tiled when the limit window is over."
        ),
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=None,
        help="Tracker state directory override (defaults to the ACC state dir).",
    )
    sub = parser.add_subparsers(dest="command")
    hide = sub.add_parser("hide", help="Minimize every rate-limited agent terminal.")
    hide.set_defaults(handler=_command_hide)
    show = sub.add_parser(
        "show", help="Restore hidden agent terminals and tile them."
    )
    show.add_argument(
        "--when-ready",
        action="store_true",
        help="Restore only terminals whose rate limit window is already over.",
    )
    show.set_defaults(handler=_command_show)
    watch = sub.add_parser(
        "watch", help="Restore hidden terminals as their rate limits expire."
    )
    watch.set_defaults(handler=_command_watch)
    return parser
