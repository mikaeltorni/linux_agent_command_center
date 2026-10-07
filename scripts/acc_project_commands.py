"""Thin ACC command integration for the independent project backend."""
import sys
import json
import argparse

from pathlib import Path

from acc_project_registry import default_workspace, set_default_workspace, repository_workspace, register_project, project_rows, legacy_project_rows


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



def parse_color(value: str) -> tuple[int, int, int]:
    """Parse the three RGB operands of the color option.

    Parameters: value - comma-separated channel tokens.
    Returns: three integer channels for domain validation by the backend.
    """
    print(f"value={value}", file=sys.stderr)
    try:
        parts = value.split(",")
        if len(parts) != 3:
            raise ValueError("three channels required")
        result = tuple(int(part) for part in parts)
    except ValueError as error:
        raise argparse.ArgumentTypeError("color requires three comma-separated integers") from error
    print(result, file=sys.stderr)
    return result


def cmd_projects(args) -> int:
    """Dispatch shared project listing or registration through ACC.

    Parameters: args - parsed project operation and registration options.
    Returns: zero on success or one for invalid project metadata.
    """
    print(f"args={args}", file=sys.stderr)
    from acc_workspace_placement import candidate_notes_files

    try:
        notes_files = candidate_notes_files(str(Path.cwd()))
        if args.project_operation == "add":
            result = register_project(args.path, name=args.name, color=args.color,
                                      label=args.label, notes_files=notes_files)
        else:
            result = project_rows(legacy_project_rows(notes_files))
    except (OSError, ValueError) as error:
        print(f"acc: {error}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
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
    projects = sub.add_parser("projects", help="list or register shared projects")
    projects.set_defaults(func=cmd_projects, project_operation="list")
    operations = projects.add_subparsers(dest="project_operation")
    operations.add_parser("list", help="print the project catalog as JSON").set_defaults(func=cmd_projects)
    add = operations.add_parser("add", help="register an existing Git repository")
    add.add_argument("path", nargs="?", default=".", help="repository path (default: current directory)")
    add.add_argument("--name", default=None, help="display name (default: directory name)")
    add.add_argument("--label", default="", help="short project label")
    add.add_argument("--color", type=parse_color, default=(59, 130, 246), help="RGB channels R,G,B (0–255)")
    add.set_defaults(func=cmd_projects)
    print(None, file=sys.stderr)
