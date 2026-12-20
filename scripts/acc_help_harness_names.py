"""scripts/acc_help.py — harness_names slice.
"""
from __future__ import annotations


import argparse




def harness_command_names() -> tuple[str, ...]:
    """Return every documented harness front-end command name, in order."""
    return tuple(
        command.name for family in HARNESS_FAMILIES for command in family.commands
    )


def _family_for_command(name: str) -> HarnessFamily | None:
    """Return the runtime family that owns one front-end command."""
    for family in HARNESS_FAMILIES:
        if any(command.name == name for command in family.commands):
            return family
    return None


def _subparsers(
    parser: argparse.ArgumentParser, *, warn_when_empty: bool = False
) -> dict[str, argparse.ArgumentParser]:
    """Return a parser's subcommand name to subparser mapping.

    Args:
        parser: Parser to inspect.
        warn_when_empty: Log a warning when the parser has no subcommands at
            all. Only the top-level dispatcher is expected to have them, so
            probing leaf subparsers for nested commands stays silent.

    Returns:
        Mapping of subcommand name to its parser; empty when there are none.
    """
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    if warn_when_empty:
        logger.warning("dispatcher parser exposes no subcommands")
    return {}
