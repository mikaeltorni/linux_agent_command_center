"""Validate a decrypted ACC archive before merging its consoles."""
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
import zipfile
from contextlib import closing, nullcontext
from pathlib import Path
from urllib.parse import quote

from portable_sessions import ENV_KEYS, FIELDS, PROVIDERS, require_registry, tracker_root
from portable_version import require_version


def require_member(path, rows):
    """Accept only native session storage and ACC workflow paths.
    Parameters: path - relative archive member, rows - private registry entries.
    Returns: None
    """
    print(f"path={path} rows=<private:{len(rows)}>", file=sys.stderr)
    parts = path.parts
    if path.is_absolute() or ".." in parts or len(parts) < 2:
        raise ValueError("Unsafe save path")
    allowed = (
        (parts[0] == "workflow" and len(parts) == 2 and path.stem in rows and path.suffix == ".md")
        or (re.fullmatch(r"\.codex(?:-[\w-]+)?", parts[0]) and parts[1] == "sessions"
            and path.suffix == ".jsonl")
        or (parts[:2] == (".claude", "projects") and path.suffix == ".jsonl")
        or parts[:2] == (".grok", "sessions")
        or parts[:3] == (".cline", "data", "sessions")
        or parts[:4] == (".vibe", "logs", "session", "unified")
        or parts[:3] in {(".gemini", "antigravity-cli", "brain"),
                         (".gemini", "antigravity-cli", "conversations")}
    )
    if not allowed:
        raise ValueError("Unexpected file in console save")
    print(None, file=sys.stderr)


def local_rows(manifest, root):
    """Rebuild launch identities from locally installed executables.
    Parameters: manifest - private archive header, root - destination tracker.
    Returns: sessions indexed by original ACC identity.
    """
    print(f"manifest=<private> root={root}", file=sys.stderr)
    require_version(manifest)
    require_registry(manifest)
    home = Path.home()
    old = manifest["home"]
    rows = {}
    for key, source in manifest["sessions"].items():
        row = {k: v for k, v in source.items() if k in FIELDS}
        kind = row["kind"]
        env = {k: v for k, v in source["launch_env"].items() if k in ENV_KEYS}
        for field, value in env.items():
            if isinstance(value, str) and value.startswith(old + "/"):
                env[field] = str(home) + value[len(old):]
        if "ACC_WORKFLOW_FILE" in env:
            env["ACC_WORKFLOW_FILE"] = str(root / "workflow" / f"{key}.md")
        project = row.get("project_path", "")
        if project.startswith(old + "/") or project == old:
            project = str(home) + project[len(old):]
        row.update(launch_env=env, project_path=project, tmux_name=f"acc-{kind}-{key[:12]}",
                   tracker_executable=str(home / ".local/bin/agent-command-center"),
                   launch_command=[str(home / ".local/bin" / PROVIDERS[kind])])
        rows[key] = row
    print(f"<private sessions:{len(rows)}>", file=sys.stderr)
    return rows


def destinations(archive, manifest, rows, root):
    """Plan all writes before touching the destination.
    Parameters: archive - open ZIP, manifest - private header, rows - consoles, root - tracker state.
    Returns: archive member to local path mapping.
    """
    print(f"archive={archive} manifest=<private> rows=<private:{len(rows)}> root={root}", file=sys.stderr)
    result = {}
    home = Path.home()
    for name in archive.namelist():
        if name in {"manifest.json", "opencode.json"}:
            continue
        path = Path(name)
        require_member(path, rows)
        parts = list(path.parts)
        if parts[0] == ".claude":
            parts[2] = parts[2].replace(manifest["home"].replace("/", "-"), str(home).replace("/", "-"), 1)
        if parts[0] == ".grok":
            parts[2] = parts[2].replace(quote(manifest["home"], safe=""), quote(str(home), safe=""), 1)
        base = root if parts[0] == "workflow" else home
        target = base.joinpath(*parts)
        if target.resolve() != target:
            raise ValueError("Refusing to follow a session symlink")
        result[name] = target
    print(f"<private paths:{len(result)}>", file=sys.stderr)
    return result


def require_schema(record, known):
    """Reject columns missing from the installed provider.
    Parameters: record - private row, known - destination columns.
    Returns: None
    """
    print(f"record=<private> known={known}", file=sys.stderr)
    if not set(record) <= known:
        raise ValueError("OpenCode schema mismatch. Update OpenCode and pull ACC first.")
    print(None, file=sys.stderr)


def require_snapshot(archive, database):
    """Check integrity and provider availability before writes.
    Parameters: archive - decrypted ZIP, database - local OpenCode file.
    Returns: None
    """
    print(f"archive={archive} database={database}", file=sys.stderr)
    if archive.testzip() or len(set(archive.namelist())) != len(archive.namelist()):
        raise ValueError("Damaged console save")
    if "opencode.json" in archive.namelist() and not database.is_file():
        raise ValueError("Initialize OpenCode on this computer before loading its sessions")
    print(None, file=sys.stderr)


def import_opencode(db, tables, old):
    """Merge selected conversations through the native destination schema.
    Parameters: db - local SQLite connection, tables - private history rows, old - source home.
    Returns: None
    """
    print(f"db={db} tables=<private> old={old}", file=sys.stderr)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN IMMEDIATE")
    for table in ("project", "session", "message", "part"):
        known = {col[1] for col in db.execute(f"PRAGMA table_info({table})")}
        for record in tables[table]:
            require_schema(record, known)
            for key in ("worktree", "directory", "path"):
                value = record.get(key)
                if isinstance(value, str) and value.startswith(old + "/"):
                    record[key] = str(Path.home()) + value[len(old):]
            columns = ",".join(f'"{key}"' for key in record)
            marks = ",".join("?" for key in record)
            db.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks}) ON CONFLICT(id) DO NOTHING",
                       tuple(record.values()))
    print(None, file=sys.stderr)


def backup_import(root, incoming, registry):
    """Retain the exact encrypted input and pre-merge registry under a private directory.
    Parameters: root - tracker state, incoming - verified encrypted file, registry - private local state.
    Returns: None
    """
    print(f"root={root} incoming={incoming} registry=<private>", file=sys.stderr)
    parent = root / "backups/transfers"
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")
    folder = Path(tempfile.mkdtemp(prefix=stamp, dir=parent))
    try:
        shutil.copyfile(incoming, folder / "incoming.acc")
        (folder / "registry.json").write_text(json.dumps(registry))
        for path in folder.iterdir():
            path.chmod(0o600)
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
    except BaseException:
        shutil.rmtree(folder)
        raise
    print(f"Local backup: {folder}")
    print(None, file=sys.stderr)


def restore(source, incoming):
    """Merge validated native files and registry entries without launching a pane.
    Parameters: source - private decrypted ZIP path, incoming - verified encrypted file.
    Returns: number of added registry entries.
    """
    print(f"source={source} incoming={incoming}", file=sys.stderr)
    from tracker_sessions import locked_registry
    root = tracker_root()
    with zipfile.ZipFile(source) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        rows = local_rows(manifest, root)
        paths = destinations(archive, manifest, rows, root)
        database = Path.home() / ".local/share/opencode/opencode.db"
        require_snapshot(archive, database)
        context = nullcontext()
        if "opencode.json" in archive.namelist():
            context = closing(sqlite3.connect(database))
        created = []
        with context as db:
            if db is not None:
                import_opencode(db, json.loads(archive.read("opencode.json")), manifest["home"])
            try:
                with locked_registry(root) as registry:
                    backup_import(root, incoming, registry)
                    current = registry["sessions"]
                    additions = rows.keys() - current.keys()
                    for name, target in paths.items():
                        if target.exists():
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        with archive.open(name) as src, open(
                            target, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)
                        ) as out:
                            created.append(target)
                            shutil.copyfileobj(src, out)
                    current.update({key: rows[key] for key in additions})
                    if db is not None:
                        db.commit()
            except BaseException:
                for target in created:
                    target.unlink(missing_ok=True)
                raise
    result = len(additions)
    print(result, file=sys.stderr)
    return result
