"""Thin ACC command integration for the independent project backend."""
import sys

from pathlib import Path

from acc_project_registry import default_workspace, set_default_workspace, repository_workspace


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



def cmd_repo_workspace(args) -> int:
    """Dispatch a parsed per-repository workspace request.

    Parameters: args - namespace with optional workspace and clear flag.
    Returns: zero on success or one for an unknown repository or invalid assignment.
    """
    print(f"args={args}", file=sys.stderr)
    from acc_workspace_placement import candidate_notes_files

    try:
        result = repository_workspace(Path.cwd(), args.workspace, clear=args.clear,
                                      notes_files=candidate_notes_files(str(Path.cwd())))
    except (OSError, ValueError) as error:
        print(f"acc: {error}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(result)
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
    parser = sub.add_parser("ws", help="read or assign this registered repository's workspace")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("workspace", type=int, nargs="?", help="workspace number from 1 through 10")
    group.add_argument("--clear", action="store_true", help="inherit the default workspace")
    parser.set_defaults(func=cmd_repo_workspace)
    print(None, file=sys.stderr)
