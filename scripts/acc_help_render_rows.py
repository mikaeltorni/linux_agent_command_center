"""scripts/acc_help.py — render_rows slice.
"""
from __future__ import annotations


import argparse
import textwrap




def _is_help_action(action: argparse.Action) -> bool:
    """Return whether an action is argparse's own ``--help`` switch."""
    return action.dest == "help"


def _option_label(action: argparse.Action) -> str:
    """Render one option as ``-x/--long VALUE`` with its metavar."""
    joined = "/".join(action.option_strings)
    if action.nargs == 0 or isinstance(
        action, (argparse._StoreConstAction, argparse._StoreTrueAction)
    ):
        return joined
    metavar = action.metavar or action.dest.upper()
    if action.nargs == "?":
        return f"{joined} [{metavar}]"
    return f"{joined} {metavar}"


def _wrap(label: str, values: list[str], indent: int = 6) -> list[str]:
    """Wrap a ``label: value, value`` line to the reference width."""
    if not values:
        return []
    prefix = f"{' ' * indent}{label:<9}"
    return textwrap.wrap(
        ", ".join(values),
        width=_WIDTH,
        initial_indent=prefix,
        subsequent_indent=" " * (indent + 9),
    )


# Column where a flag row's description starts, relative to the row indent.
_LABEL_COLUMN = 24


def _render_rows(
    heading: str,
    rows: list[tuple[str, str]],
    indent: int = 6,
) -> list[str]:
    """Render ``label -> description`` pairs one per line under a heading.

    Flags are the part of the reference operators scan for, so each one gets its
    own aligned row instead of being folded into a wrapped prose paragraph where
    short switches such as ``-ng`` and ``-nn`` disappear.

    Args:
        heading: Section heading printed above the rows (e.g. ``options:``).
        rows: ``(label, description)`` pairs; an empty description prints the
            label alone.
        indent: Indentation of the heading; rows are indented two further.

    Returns:
        The rendered lines, or an empty list when there are no rows.
    """
    if not rows:
        return []
    lines = [f"{' ' * indent}{heading}"]
    row_indent = " " * (indent + 2)
    description_indent = " " * (indent + 2 + _LABEL_COLUMN)
    for label, description in rows:
        if not description:
            lines.append(f"{row_indent}{label}")
            continue
        if len(label) >= _LABEL_COLUMN:
            lines.append(f"{row_indent}{label}")
            lines.extend(
                textwrap.wrap(
                    description,
                    width=_WIDTH,
                    initial_indent=description_indent,
                    subsequent_indent=description_indent,
                )
            )
            continue
        first = f"{row_indent}{label:<{_LABEL_COLUMN}}"
        wrapped = textwrap.wrap(
            description,
            width=_WIDTH,
            initial_indent=first,
            subsequent_indent=description_indent,
        )
        lines.extend(wrapped)
    return lines
