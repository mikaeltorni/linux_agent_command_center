"""Portable ACC console registry and native provider histories."""
import json
import os
import re
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path

from portable_version import require_version

PROVIDERS = {
    "codex": "codex", "openrouter": "openrouter", "nvidia": "nvidia",
    "qwen": "qwen-local", "claude": "claude", "grok": "grok",
    "vibe": "vibe-acc", "cline": "cline", "opencode": "opencode",
    "antigravity": "antigravity-acc",
}
FIELDS = {
    "id", "kind", "project_name", "project_path", "summary", "copy_prompt",
    "created_at", "last_opened_at", "runtime_session_id", "session_tags",
    "observed_model", "observed_reasoning_effort", "terminal_monitor",
}
ENV_KEYS = {
    "CODEX_HOME", "CODEX_AGENT_PROJECT_NAME", "CODEX_AGENT_PROJECT_PATH",
    "CODEX_AGENT_FEATURE_KEY", "CODEX_AGENT_LABEL", "CODEX_AGENT_MODEL_NAME",
    "CODEX_AGENT_INSTANCE", "ACC_CODEX_INSTANCE", "ACC_WORKFLOW_FILE",
    "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", "ACC_VIBE_SESSION_ID",
    "ACC_OPENCODE_SESSION_ID", "ACC_ANTIGRAVITY_SESSION_ID",
    "GROK_HOME", "CLAUDE_CONFIG_DIR", "VIBE_HOME", "CLINE_HOME", "XDG_DATA_HOME",
}


def tracker_root():
    """Find the active tracker state.
    Parameters: none
    Returns: state directory.
    """
    print("parameters=none", file=sys.stderr)
    root = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR",
                               Path.home() / ".local/state/codex-agent-tracker"))
    print(root, file=sys.stderr)
    return root


def require_registry(data):
    """Check the registry contract before copying any data.
    Parameters: data - private registry document.
    Returns: None
    """
    print("data=<private registry>", file=sys.stderr)
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        raise ValueError("Unsupported registry. Pull ACC and reinstall before transfer.")
    for key, row in data["sessions"].items():
        if (not isinstance(row, dict) or row.get("id") != key
                or not re.fullmatch(r"[a-zA-Z0-9_-]+", key)
                or row.get("kind") not in PROVIDERS
                or not isinstance(row.get("launch_env", {}), dict)
                or not re.fullmatch(r"[a-zA-Z0-9_-]*", row.get("runtime_session_id") or "")):
            raise ValueError("Unsupported session. Pull ACC and reinstall before transfer.")
    print(None, file=sys.stderr)


def provider_files(rows):
    """Index native histories by exact ACC runtime identity.
    Parameters: rows - registered private consoles.
    Returns: home-relative paths for registered sessions.
    """
    print(f"rows=<private:{len(rows)}>", file=sys.stderr)
    home = Path.home()
    files = set()
    codex = {}
    for row in rows.values():
        rid = row.get("runtime_session_id")
        if not rid:
            continue
        kind, env = row["kind"], row["launch_env"]
        if kind in {"codex", "openrouter", "nvidia", "qwen"}:
            default = ".codex" if kind == "codex" else f".codex-{kind}"
            base = Path(env.get("CODEX_HOME") or home / default)
            codex.setdefault(base, set()).add(rid)
            continue
        patterns = {
            "claude": [f".claude/projects/*/{rid}.jsonl", f".claude/projects/*/{rid}/subagents/*.jsonl"],
            "grok": [f".grok/sessions/*/{rid}/**/*"],
            "cline": [f".cline/data/sessions/{rid}/*.json"],
            "vibe": [f".vibe/logs/session/unified/{rid}/**/*"],
            "antigravity": [f".gemini/antigravity-cli/conversations/{rid}.db",
                            f".gemini/antigravity-cli/brain/{rid}/.system_generated/logs/*.jsonl"],
        }
        for pattern in patterns.get(kind, []):
            files.update(home.glob(pattern))
    for base, ids in codex.items():
        for path in (base / "sessions").rglob("*.jsonl"):
            if any(path.stem.endswith("-" + rid) for rid in ids):
                files.add(path)
    result = sorted(path.relative_to(home) for path in files
                    if path.is_file() and path.resolve() == path and path.suffix != ".lock")
    print(f"<private history paths:{len(result)}>", file=sys.stderr)
    return result


def opencode_history(rows):
    """Select OpenCode conversations and only their required database rows.
    Parameters: rows - private registry entries.
    Returns: table records scoped to the registered session IDs.
    """
    print(f"rows=<private:{len(rows)}>", file=sys.stderr)
    ids = {row["runtime_session_id"] for row in rows.values()
           if row["kind"] == "opencode" and row.get("runtime_session_id")}
    path = Path.home() / ".local/share/opencode/opencode.db"
    tables = {}
    if ids and path.is_file():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            db.execute("CREATE TEMP TABLE wanted(id TEXT PRIMARY KEY)")
            db.executemany("INSERT INTO wanted VALUES (?)", [(key,) for key in ids])
            for table, field in (("project", "id"), ("session", "id"),
                                 ("message", "session_id"), ("part", "session_id")):
                query = "SELECT id FROM wanted"
                if table == "project":
                    query = f"SELECT project_id FROM session WHERE id IN ({query})"
                records = db.execute(f"SELECT * FROM {table} WHERE {field} IN ({query})")
                tables[table] = [dict(record) for record in records]
            for project in tables["project"]:
                project.pop("commands", None)
    print("<private database rows>", file=sys.stderr)
    return tables


def export_sessions(target):
    """Write a new private ZIP snapshot without replacing any existing file.
    Parameters: target - unused local staging path.
    Returns: None
    """
    print(f"target={target}", file=sys.stderr)
    version = require_version()
    root = tracker_root()
    data = json.loads((root / "sessions/registry.json").read_text())
    require_registry(data)
    rows = data["sessions"]
    for key, row in rows.items():
        rows[key] = {field: row[field] for field in FIELDS if field in row}
        rows[key]["launch_env"] = {k: v for k, v in row.get("launch_env", {}).items() if k in ENV_KEYS}
    manifest = dict(**version, home=str(Path.home()), root=str(root), sessions=rows)
    with open(target, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        try:
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
                archive.writestr("manifest.json", json.dumps(manifest))
                for path in provider_files(rows):
                    archive.write(Path.home() / path, str(path))
                for key in rows:
                    workflow = root / "workflow" / f"{key}.md"
                    if workflow.is_file() and not workflow.is_symlink():
                        archive.write(workflow, f"workflow/{key}.md")
                history = opencode_history(rows)
                if history:
                    archive.writestr("opencode.json", json.dumps(history))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    print(None, file=sys.stderr)
