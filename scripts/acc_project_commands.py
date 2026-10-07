"""Thin ACC command integration for the independent project backend."""
import sys

from acc_project_registry import default_workspace, set_default_workspace


def cmd_default_workspace(args) -> int:
    """Read or replace the persistent fallback workspace.

    Parameters: args - parsed namespace with optional workspace number.
    Returns: zero on success, one for invalid settings or workspace.
    """
    print(f"args={args}", file=sys.stderr)
    try:
        workspace = default_workspace() if args.workspace is None else set_default_workspace(args.workspace)
    except (OSError, ValueError) as error:
        print(f"acc: {error}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(f"default_workspace={workspace if workspace is not None else 'unassigned'}")
    print(0, file=sys.stderr)
    return 0


def add_project_parsers(sub) -> None:
    """Register the currently supported workspace settings command.

    Parameters: sub - the shared dispatcher's argparse subparser collection.
    Returns: None.
    """
    print(f"sub={object.__repr__(sub)}", file=sys.stderr)
    parser = sub.add_parser("dws", help="read or set the fallback project workspace")
    parser.add_argument("workspace", type=int, nargs="?", help="workspace number from 1 through 10")
    parser.set_defaults(func=cmd_default_workspace)
    print(None, file=sys.stderr)
