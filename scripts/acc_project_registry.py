"""Compatibility facade for the native ACC project registry."""
from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

import acc_native

DEFAULT_WORKSPACE = 6
PROJECT_FIELDS = frozenset(("id", "name", "color", "path", "hidden", "workspace", "vibe", "cannot_one_agent", "label", "agent_codex_instance"))

def _call(action: str, **fields: object) -> object:
    """Call a native action. Parameters: action - operation; fields - operands. Returns: result; raises ValueError for refusals."""
    print(f"action={action} fields={sorted(fields)}", file=sys.stderr)
    try:
        result = acc_native.call(None, "project_registry", action=action, **fields)
    except RuntimeError as error:
        print(f"error_type={type(error).__name__}", file=sys.stderr)
        message = str(error)
        prefix = "native project_registry failed: "
        if message.startswith(prefix):
            message = message[len(prefix):]
        raise ValueError(message) from error
    print(f"result_type={type(result).__name__}", file=sys.stderr)
    return result

def _paths(notes_files) -> list[str]:
    """Convert notes candidates. Parameters: notes_files - path-like candidates. Returns: JSON string paths."""
    print(f"notes_files_count={len(notes_files)}", file=sys.stderr)
    result = [str(path) for path in notes_files]
    print(f"result_count={len(result)}", file=sys.stderr)
    return result

def registry_path() -> Path:
    """Locate the shared metadata file. Parameters: none. Returns: the configured path."""
    print("parameters=none", file=sys.stderr)
    result = Path(_call("path"))
    print(result, file=sys.stderr)
    return result

def read_registry() -> dict:
    """Read metadata without rewriting it. Parameters: none. Returns: the stored mapping."""
    print("parameters=none", file=sys.stderr)
    result = _call("read")
    print(f"result_keys={sorted(result)}", file=sys.stderr)
    return result

def update_registry(update) -> dict:
    """Apply a callable under the shared lock. Parameters: update - metadata mutation. Returns: saved metadata."""
    print(f"update_type={type(update).__name__}", file=sys.stderr)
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
    print(f"document_keys={sorted(document)}", file=sys.stderr)
    return document

def validate_workspace(workspace: int) -> int:
    """Validate a workspace. Parameters: workspace - proposed number. Returns: the valid number."""
    print(f"workspace={workspace}", file=sys.stderr)
    result = _call("validate_workspace", workspace=workspace)
    print(result, file=sys.stderr)
    return result

def default_workspace() -> int | None:
    """Read the fallback workspace. Parameters: none. Returns: the workspace or None."""
    print("parameters=none", file=sys.stderr)
    result = _call("default_workspace")
    print(result, file=sys.stderr)
    return result

def set_default_workspace(workspace: int) -> int:
    """Persist the fallback. Parameters: workspace - new number. Returns: the saved number."""
    print(f"workspace={workspace}", file=sys.stderr)
    result = _call("set_default_workspace", workspace=workspace)
    print(result, file=sys.stderr)
    return result

def project_rows(legacy: list[dict], *, source: str | None = None) -> list[dict]:
    """Overlay shared assignments. Parameters: legacy - legacy rows; source - owning notes file. Returns: effective rows."""
    print(f"legacy_count={len(legacy)} source={source}", file=sys.stderr)
    result = _call("project_rows", legacy=legacy, source=str(source) if source is not None else None)
    print(f"result_count={len(result)}", file=sys.stderr)
    return result

def save_workspace(project_path: str, workspace: int | None) -> None:
    """Save one assignment. Parameters: project_path - repository; workspace - number or None. Returns: None."""
    print(f"project_path={project_path} workspace={workspace}", file=sys.stderr)
    result = _call("save_workspace", project_path=str(project_path), workspace=workspace)
    print(result, file=sys.stderr)
    return result

def repository_root(path: str | Path) -> Path:
    """Resolve a primary checkout. Parameters: path - repository directory. Returns: the physical root."""
    print(f"path={path}", file=sys.stderr)
    result = Path(_call("repository_root", path=str(path)))
    print(result, file=sys.stderr)
    return result

def legacy_project_rows(notes_files) -> list[dict]:
    """Read legacy rows. Parameters: notes_files - document candidates. Returns: the first available rows."""
    print(f"notes_files_count={len(notes_files)}", file=sys.stderr)
    result = _call("legacy_project_rows", notes_files=_paths(notes_files))
    print(f"result_count={len(result)}", file=sys.stderr)
    return result

def repository_workspace(path: str | Path, workspace: int | None, *, clear: bool, notes_files) -> str:
    """Read or change a repository workspace. Parameters: path - checkout; workspace - assignment; clear - inherit; notes_files - candidates. Returns: the report."""
    print(f"path={path} workspace={workspace} clear={clear}", file=sys.stderr)
    result = _call("repository_workspace", path=str(path), workspace=workspace, clear=clear, notes_files=_paths(notes_files))
    print(f"result_length={len(result)}", file=sys.stderr)
    return result

def validate_projects(projects) -> None:
    """Validate a catalog. Parameters: projects - proposed rows. Returns: None."""
    print(f"projects_type={type(projects).__name__}", file=sys.stderr)
    result = _call("validate_projects", projects=projects)
    print(result, file=sys.stderr)
    return result

def validate_color(color) -> None:
    """Validate RGB channels. Parameters: color - three channels. Returns: None."""
    print(f"color_type={type(color).__name__}", file=sys.stderr)
    result = _call("validate_color", color=color)
    print(result, file=sys.stderr)
    return result

def catalog_source(notes_files) -> str | None:
    """Choose a notes owner. Parameters: notes_files - candidates. Returns: the selected path or None."""
    print(f"notes_files_count={len(notes_files)}", file=sys.stderr)
    result = _call("catalog_source", notes_files=_paths(notes_files))
    print(result, file=sys.stderr)
    return result

def register_project(path: str | Path, *, name: str | None, color, label: str, notes_files) -> dict:
    """Register a repository. Parameters: path - checkout; name - display name; color - channels; label - tag; notes_files - candidates. Returns: the project row."""
    print(f"path={path} name={name} label={label}", file=sys.stderr)
    result = _call("register_project", path=str(path), name=name, color=color, label=label, notes_files=_paths(notes_files))
    print(f"result_keys={sorted(result)}", file=sys.stderr)
    return result

def merge_projects(before: list[dict], after: list[dict], *, legacy: list[dict], source: str | None) -> list[dict]:
    """Merge catalog edits. Parameters: before - old rows; after - requested rows; legacy - baseline; source - notes owner. Returns: merged rows."""
    print(f"before_count={len(before)} after_count={len(after)} source={source}", file=sys.stderr)
    result = _call("merge_projects", before=before, after=after, legacy=legacy, source=str(source) if source is not None else None)
    print(f"result_count={len(result)}", file=sys.stderr)
    return result
