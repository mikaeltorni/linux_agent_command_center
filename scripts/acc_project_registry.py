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
PROJECT_FIELDS = frozenset(("id", "name", "color", "path", "hidden", "workspace", "vibe", "cannot_one_agent", "label", "agent_codex_instance"))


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


def project_rows(legacy: list[dict], *, source: str | None = None) -> list[dict]:
    """Overlay shared workspace assignments onto existing project records.

    Parameters: legacy - project records from the existing interface; source - notes document owning those legacy records.
    Returns: copied project records with shared assignments applied.
    """
    print(f"legacy={legacy} source={source}", file=sys.stderr)
    document = read_registry()
    stored_source = document.get("notes_source")
    use_shared = source is None or stored_source is None or Path(source).resolve() == Path(stored_source).resolve()
    rows = document.get("projects", legacy) if use_shared else legacy
    if "projects" in document and use_shared:
        validate_projects(rows)
        known_ids = {row["id"] for row in rows}
        removed = set(document.get("removed_projects", []))
        if stored_source is not None:
            rows = [*rows, *(row for row in legacy if row.get("id") and row["id"] not in known_ids and row["id"] not in removed)]
        validate_projects(rows)
    overrides = document.get("workspace_overrides", {})
    result = []
    legacy_by_id = {row.get("id"): row for row in legacy}
    for row in rows:
        extras = {key: value for key, value in legacy_by_id.get(row.get("id"), {}).items() if key not in PROJECT_FIELDS}
        updated = {**extras, **row}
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
    explicit = os.environ.get("PHRASE_AUTOMATION_NOTES_FILE")
    candidates = [Path(explicit)] if explicit else notes_files
    for path in candidates:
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
        raise ValueError("repository is not registered; run acc projects add first")
    assigned = project.get("workspace")
    if clear or workspace is not None:
        assigned = None if clear else workspace
        save_workspace(str(root), assigned)
    effective = assigned if assigned is not None else default_workspace()
    result = f"workspace={effective}" + (" (default)" if assigned is None else "") + f"\nproject={root}"
    print(result, file=sys.stderr)
    return result


def validate_projects(projects) -> None:
    """Validate shared catalog fields used by both public interfaces.

    Parameters: projects - proposed ordered catalog.
    Returns: None.
    """
    print(f"projects={projects}", file=sys.stderr)
    if not isinstance(projects, list) or len(projects) > 50:
        raise ValueError("projects must be a list of at most 50 entries")
    ids = set()
    for row in projects:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"] or row["id"] in ids:
            raise ValueError("projects require unique stable ids")
        ids.add(row["id"])
        if not isinstance(row.get("name"), str) or not row["name"].strip():
            raise ValueError("project name must not be blank")
        validate_color(row.get("color"))
    print(None, file=sys.stderr)


def validate_color(color) -> None:
    """Validate the RGB channels accepted by the existing Projects interface.

    Parameters: color - three integer color channels.
    Returns: None.
    """
    print(f"color={color}", file=sys.stderr)
    if not isinstance(color, (list, tuple)) or len(color) != 3 or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color):
        raise ValueError("color must contain three integer channels from 0 through 255")
    print(None, file=sys.stderr)


def catalog_source(notes_files) -> str | None:
    """Find the legacy document associated with catalog adoption.

    Parameters: notes_files - ordered legacy notes candidates.
    Returns: the first existing document, or the first candidate for a fresh installation.
    """
    print(f"notes_files={notes_files}", file=sys.stderr)
    explicit = os.environ.get("PHRASE_AUTOMATION_NOTES_FILE")
    candidates = [Path(explicit)] if explicit else list(notes_files)
    path = next((Path(path) for path in candidates if Path(path).is_file()), Path(candidates[0]) if candidates else None)
    result = str(path.expanduser().resolve()) if path is not None else None
    print(result, file=sys.stderr)
    return result


def register_project(path: str | Path, *, name: str | None, color, label: str, notes_files) -> dict:
    """Register an existing repository while preserving legacy identities.

    Parameters: path - repository or subdirectory; name - optional display name; color - RGB channels; label - short display tag; notes_files - compatibility catalog candidates.
    Returns: the new project record, or the existing record for the same repository.
    """
    print(f"path={path} name={name} color={color} label={label} notes_files={notes_files}", file=sys.stderr)
    import uuid

    root = repository_root(path)
    normalized = " ".join((root.name if name is None else name).split())
    if not normalized:
        raise ValueError("project name must not be blank")
    validate_color(color)
    legacy = legacy_project_rows(notes_files)
    source = catalog_source(notes_files)
    entry = {"id": str(uuid.uuid4()), "name": normalized, "color": list(color), "path": str(root)}
    if label.strip():
        entry["label"] = " ".join(label.split())
    document = update_registry(lambda current: _register_in_document(current, entry, legacy, source))
    result = next(row for row in document["projects"] if row.get("path") and Path(row["path"]).expanduser().resolve() == root)
    print(result, file=sys.stderr)
    return result


def _register_in_document(document: dict, entry: dict, legacy: list[dict], source: str | None) -> None:
    """Own repository uniqueness and catalog capacity inside the write lock.

    Parameters: document - latest ACC metadata; entry - proposed project; legacy - compatibility records; source - legacy notes path.
    Returns: None.
    """
    print(f"document={document} entry={entry} legacy={legacy} source={source}", file=sys.stderr)
    projects = project_rows(legacy)
    validate_projects(projects)
    existing = next((row for row in projects if row.get("path") and Path(row["path"]).expanduser().resolve() == Path(entry["path"])), None)
    if existing is None:
        if len(projects) >= 50:
            raise ValueError("project catalog is full (50 projects)")
        projects.append(entry)
    document["projects"] = projects
    document.setdefault("notes_source", source)
    print(None, file=sys.stderr)


def _merge_project_changes(current: list[dict], before: list[dict], after: list[dict]) -> list[dict]:
    """Merge changed project fields without replacing concurrent metadata.

    Parameters: current - latest shared records; before - interface read snapshot; after - requested interface result.
    Returns: ordered records with only the requested changes applied.
    """
    print(f"current={current} before={before} after={after}", file=sys.stderr)
    original = {row["id"]: row for row in before}
    desired = {row["id"]: row for row in after}
    merged = {row["id"]: dict(row) for row in current}
    missing = object()
    for identity, old in original.items():
        if identity not in desired:
            if identity in merged and merged[identity] != old:
                raise ValueError("project changed concurrently; reopen the project menu")
            merged.pop(identity, None)
    for identity, new in desired.items():
        old = original.get(identity)
        if old is None:
            if identity in merged and merged[identity] != new:
                raise ValueError("project id changed concurrently")
            merged[identity] = dict(new)
            continue
        if identity not in merged:
            if new != old:
                raise ValueError("project was removed concurrently")
            continue
        for field in old.keys() | new.keys():
            previous, requested = old.get(field, missing), new.get(field, missing)
            if previous == requested:
                continue
            latest = merged[identity].get(field, missing)
            if latest != previous and latest != requested:
                raise ValueError("project changed concurrently; reopen the project menu")
            if requested is missing:
                merged[identity].pop(field, None)
            else:
                merged[identity][field] = requested
    before_order = [row["id"] for row in before]
    after_order = [row["id"] for row in after]
    order = after_order if before_order != after_order else [row["id"] for row in current]
    order = [*order, *(identity for identity in merged if identity not in order)]
    result = [merged[identity] for identity in order if identity in merged]
    validate_projects(result)
    print(result, file=sys.stderr)
    return result


def merge_projects(before: list[dict], after: list[dict], *, legacy: list[dict], source: str | None) -> list[dict]:
    """Persist one interface's catalog changes while preserving concurrent edits.

    Parameters: before - original effective records; after - edited records; legacy - compatibility baseline; source - owning notes document or None for ACC.
    Returns: the merged effective project records.
    """
    print(f"before={before} after={after} legacy={legacy} source={source}", file=sys.stderr)
    validate_projects(after)
    if before == after:
        print(after, file=sys.stderr)
        return after
    document = update_registry(lambda current: _merge_in_document(current, before, after, legacy, source))
    stored_source = document.get("notes_source")
    unrelated = source is not None and stored_source is not None and Path(source).resolve() != Path(stored_source).resolve()
    result = after if unrelated else project_rows(document.get("projects", after), source=source)
    print(result, file=sys.stderr)
    return result


def _merge_in_document(document: dict, before: list[dict], after: list[dict], legacy: list[dict], source: str | None) -> None:
    """Own catalog adoption and workspace-key cleanup inside the write lock.

    Parameters: document - latest metadata; before - interface snapshot; after - edited records; legacy - compatibility records; source - notes owner.
    Returns: None.
    """
    print(f"document={document} before={before} after={after} legacy={legacy} source={source}", file=sys.stderr)
    stored_source = document.get("notes_source")
    if source is not None and stored_source is not None and Path(source).resolve() != Path(stored_source).resolve():
        print(None, file=sys.stderr)
        return
    current = project_rows(legacy)
    result = _merge_project_changes(current, before, after)
    overrides = document.setdefault("workspace_overrides", {})
    by_id = {row["id"]: row for row in result}
    for old in before:
        previous = old.get("path")
        replacement = by_id.get(old["id"], {}).get("path")
        if previous and previous != replacement:
            key = str(Path(previous).expanduser().resolve())
            if key in overrides:
                workspace = overrides.pop(key)
                if replacement:
                    overrides[str(Path(replacement).expanduser().resolve())] = workspace
    document["projects"] = result
    removed = set(document.get("removed_projects", []))
    removed.update(row["id"] for row in before if row["id"] not in by_id)
    removed.difference_update(row["id"] for row in after)
    document["removed_projects"] = sorted(removed)
    document.setdefault("notes_source", source)
    print(None, file=sys.stderr)
