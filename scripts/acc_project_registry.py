"""ACC-owned desktop settings shared with project-management interfaces.

The stdlib-only backend can be installed and used without Phrase Automation.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

DEFAULT_WORKSPACE = 6


def registry_path() -> Path:
    """Locate the shared ACC metadata file.

    Parameters: none.
    Returns: the configured metadata path.
    """
    print("parameters=none", file=sys.stderr)
    configured = os.environ.get("ACC_PROJECTS_FILE")
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    result = Path(configured).expanduser() if configured else root / "agent-command-center/projects.json"
    print(result, file=sys.stderr)
    return result


def read_registry() -> dict:
    """Read shared metadata without creating or rewriting files.

    Parameters: none.
    Returns: stored metadata, or an empty mapping before first configuration.
    """
    print("parameters=none", file=sys.stderr)
    path = registry_path()
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        result = {}
    if not isinstance(result, dict):
        raise ValueError("ACC project settings must be a JSON object")
    print(result, file=sys.stderr)
    return result


def update_registry(update) -> dict:
    """Apply one metadata operation under a cross-process lock.

    Parameters: update - callable mutating the latest metadata mapping.
    Returns: the atomically saved metadata.
    """
    print(f"update={update}", file=sys.stderr)
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        document = read_registry()
        update(document)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    print(document, file=sys.stderr)
    return document


def validate_workspace(workspace: int) -> int:
    """Validate the existing one-based desktop workspace range.

    Parameters: workspace - proposed workspace number.
    Returns: the valid workspace number.
    """
    print(f"workspace={workspace}", file=sys.stderr)
    if type(workspace) is not int or not 1 <= workspace <= 10:
        raise ValueError("workspace must be an integer from 1 through 10")
    print(workspace, file=sys.stderr)
    return workspace


def default_workspace() -> int | None:
    """Resolve an environment override followed by persistent settings.

    Parameters: none.
    Returns: the fallback workspace, or None when not configured.
    """
    print("parameters=none", file=sys.stderr)
    override = os.environ.get("ACC_DEFAULT_WORKSPACE", "").strip()
    result = validate_workspace(int(override)) if override else read_registry().get("default_workspace", DEFAULT_WORKSPACE)
    if result is not None:
        result = validate_workspace(result)
    print(result, file=sys.stderr)
    return result


def set_default_workspace(workspace: int) -> int:
    """Persist the fallback without changing any explicit assignment.

    Parameters: workspace - fallback workspace number.
    Returns: the saved workspace number.
    """
    print(f"workspace={workspace}", file=sys.stderr)
    validate_workspace(workspace)
    update_registry(lambda document: document.update(default_workspace=workspace))
    print(workspace, file=sys.stderr)
    return workspace


def project_rows(legacy: list[dict]) -> list[dict]:
    """Overlay shared workspace assignments onto existing project records.

    Parameters: legacy - project records from the existing interface.
    Returns: copied project records with shared assignments applied.
    """
    print(f"legacy={legacy}", file=sys.stderr)
    document = read_registry()
    overrides = document.get("workspace_overrides", {})
    result = []
    for row in legacy:
        updated = dict(row)
        path = str(Path(row["path"]).expanduser().resolve()) if row.get("path") else None
        if path in overrides:
            workspace = overrides[path]
            if workspace is None:
                updated.pop("workspace", None)
            else:
                updated["workspace"] = validate_workspace(workspace)
        result.append(updated)
    print(result, file=sys.stderr)
    return result


def save_workspace(project_path: str, workspace: int | None) -> None:
    """Save or clear one repository's assignment without touching notes.

    Parameters: project_path - registered repository path; workspace - assignment or None to inherit.
    Returns: None.
    """
    print(f"project_path={project_path} workspace={workspace}", file=sys.stderr)
    if workspace is not None:
        validate_workspace(workspace)
    path = str(Path(project_path).expanduser().resolve())
    update_registry(lambda document: document.setdefault("workspace_overrides", {}).update({path: workspace}))
    print(None, file=sys.stderr)


def repository_root(path: str | Path) -> Path:
    """Resolve the primary Git checkout from a directory or linked worktree.

    Parameters: path - directory within a working repository.
    Returns: the physical primary repository root.
    """
    print(f"path={path}", file=sys.stderr)
    import subprocess

    completed = subprocess.run(["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"], capture_output=True, text=True, check=False)
    if completed.returncode:
        raise ValueError("current directory is not inside a Git repository")
    root, common = completed.stdout.strip().splitlines()
    common_path = Path(common).resolve()
    if common_path.name == ".git":
        result = common_path.parent
    else:
        listed = subprocess.run(["git", "-C", root, "worktree", "list", "--porcelain"], capture_output=True, text=True, check=True)
        result = Path(listed.stdout.splitlines()[0].removeprefix("worktree ")).resolve()
    print(result, file=sys.stderr)
    return result


def legacy_project_rows(notes_files) -> list[dict]:
    """Read the first available legacy project catalog without modifying it.

    Parameters: notes_files - ordered notes document candidates.
    Returns: existing project records, or an empty list.
    """
    print(f"notes_files={notes_files}", file=sys.stderr)
    for path in notes_files:
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rows = document.get("projects") if isinstance(document, dict) else None
        if isinstance(rows, list):
            result = [row for row in rows if isinstance(row, dict)]
            print(result, file=sys.stderr)
            return result
    print([], file=sys.stderr)
    return []


def repository_workspace(path: str | Path, workspace: int | None, *, clear: bool, notes_files) -> str:
    """Read or change the workspace of a registered repository.

    Parameters: path - current directory; workspace - requested assignment or None for query; clear - inherit default; notes_files - legacy catalog candidates.
    Returns: a workspace report for the matched repository.
    """
    print(f"path={path} workspace={workspace} clear={clear} notes_files={notes_files}", file=sys.stderr)
    if workspace is not None:
        validate_workspace(workspace)
    root = repository_root(path)
    projects = project_rows(legacy_project_rows(notes_files))
    project = next((row for row in projects if row.get("path") and Path(row["path"]).expanduser().resolve() == root), None)
    if project is None:
        raise ValueError("repository is not registered; add it in Phrase Automation's Projects menu")
    assigned = project.get("workspace")
    if clear or workspace is not None:
        assigned = None if clear else workspace
        save_workspace(str(root), assigned)
    effective = assigned if assigned is not None else default_workspace()
    result = f"workspace={effective}" + (" (default)" if assigned is None else "") + f"\nproject={root}"
    print(result, file=sys.stderr)
    return result
