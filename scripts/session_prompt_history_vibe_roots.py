"""scripts/session_prompt_history.py — vibe_roots slice.
"""
from __future__ import annotations


import json
import os
import re
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable




def _vibe_transcript_roots(entry: dict[str, Any], env: dict[str, Any]) -> list[Path]:
    """List candidate transcript roots for one Vibe registry row, saved path first.

    Parameters: entry - ACC registry row for one vibe session; env - its launch_env mapping.
    Returns: absolute session directories named after the runtime id, possibly empty.
    """
    print("entry=<private session> env=<private launch environment>")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        print([])
        return []
    roots: list[Path] = []
    saved = Path(str(entry.get("vibe_transcript_path") or ""))
    if saved.is_absolute() and saved.name == runtime_id:
        roots.append(saved)
    home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
    roots.append(Path(home).expanduser() / "logs" / "session" / "unified" / runtime_id)
    print(roots)
    return roots


@lru_cache(maxsize=256)
def _vibe_meta_model(path: Path, modified_ns: int, size: int) -> str:
    """Read the active model recorded in one session's meta.json.

    Parameters: path - meta.json path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the session's configured active model id, or "" when meta.json lacks one.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        config = meta.get("config") if isinstance(meta, dict) else None
        if isinstance(config, dict):
            result = str(config.get("active_model") or config.get("model_name") or "").strip()
    except (OSError, ValueError):
        result = ""
    print(result)
    return result


@lru_cache(maxsize=256)
def _vibe_meta_effort(path: Path, modified_ns: int, size: int) -> str:
    """Read the active thinking level recorded in one session's meta.json.

    Parameters: path - meta.json path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the session's configured lowercase thinking level, or "" when meta.json lacks one.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        config = meta.get("config") if isinstance(meta, dict) else None
        if isinstance(config, dict):
            result = str(config.get("reasoning_effort") or config.get("thinking") or "").strip().lower()
    except (OSError, ValueError):
        result = ""
    print(result)
    return result


@lru_cache(maxsize=64)
def _vibe_config_model(path: Path, modified_ns: int, size: int) -> str:
    """Read the default active model from a Vibe config.toml.

    Parameters: path - config.toml path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the configured active_model id, or "" when unset or unreadable.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        text = path.read_text(encoding="utf-8")
        if tomllib is not None:
            try:
                value = tomllib.loads(text).get("active_model")
                result = value.strip() if isinstance(value, str) else ""
            except Exception:
                result = ""
        if not result:
            match = re.search(r'^\s*active_model\s*=\s*"([^"]+)"', text, re.MULTILINE)
            result = match.group(1).strip() if match else ""
    except OSError:
        result = ""
    print(result)
    return result


@lru_cache(maxsize=64)
def _vibe_config_thinking(path: Path, modified_ns: int, size: int, active_model: str) -> str:
    """Read the default thinking level of the active model from a Vibe config.toml.

    Parameters: path - config.toml path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation; active_model - resolved active model id or alias.
    Returns: the ``[[models]]`` entry thinking for ``active_model``, else the top-level
        ``thinking`` value, lowercase, or "" when unset or unreadable.
    """
    print(f"path={path} modified_ns={modified_ns} size={size} active_model={active_model}")
    result = ""
    try:
        text = path.read_text(encoding="utf-8")
        if tomllib is not None:
            try:
                document = tomllib.loads(text)
                models = document.get("models")
                wanted = active_model.strip().casefold()
                if isinstance(models, list) and wanted:
                    for model_entry in models:
                        if not isinstance(model_entry, dict):
                            continue
                        spellings = {str(model_entry.get(key) or "").casefold() for key in ("alias", "id", "name")}
                        thinking = model_entry.get("thinking")
                        if wanted in spellings and isinstance(thinking, str) and thinking.strip():
                            result = thinking.strip().lower()
                            break
                if not result:
                    top_level = document.get("thinking")
                    if isinstance(top_level, str) and top_level.strip():
                        result = top_level.strip().lower()
            except Exception:
                result = ""
        if not result:
            match = re.search(r'^\s*thinking\s*=\s*"([^"]+)"', text, re.MULTILINE)
            result = match.group(1).strip().lower() if match else ""
    except OSError:
        result = ""
    print(result)
    return result


def _vibe_journal_completion(roots: list[Path], field: str) -> str:
    """Scan session journals newest-first for one agent_config completion field.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots;
        field - completion key to read, e.g. ``model`` or ``reasoning_effort``.
    Returns: the last recorded completion value in the newest segment that has one, or "".
    """
    print(f"roots={roots} field={field}")
    result = ""
    files: list[Path] = []
    for root in roots:
        journal = root / "journal"
        if journal.is_dir():
            files.extend(sorted(journal.glob("*.jsonl")))
    for path in reversed(files):
        found = ""
        for record in _records([path]):
            payload = record.get("payload")
            session_api = payload.get("session_api") if isinstance(payload, dict) else None
            agent_config = session_api.get("agent_config") if isinstance(session_api, dict) else None
            completion = agent_config.get("completion") if isinstance(agent_config, dict) else None
            value = completion.get(field) if isinstance(completion, dict) else None
            if isinstance(value, str) and value.strip():
                found = value.strip()
        if found:
            result = found
            break
    print(result)
    return result
