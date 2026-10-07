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

DEFAULT_WORKSPACE = None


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
