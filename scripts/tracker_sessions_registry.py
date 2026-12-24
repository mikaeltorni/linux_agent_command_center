"""tracker_sessions.py — registry state paths, locking, task/feature labels and basic tmux session queries.
"""
from __future__ import annotations


import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call, report_failure
from openrouter_key import fallback_session_label




def state_dir() -> Path:
    """Return the tracker state directory from the environment."""
    return Path(
        os.environ.get(
            "ACC_TRACKER_STATE_DIR",
            Path.home() / ".local/state/codex-agent-tracker",
        )
    )


def sessions_enabled() -> bool:
    """Return whether fresh launches should be wrapped in dedicated tmux sessions."""
    raw = os.environ.get("ACC_SESSIONS", "").strip().lower()
    return raw in TRUTHY


def session_run_active() -> bool:
    """Return whether the current process is executing inside a wrapped session."""
    return os.environ.get("ACC_SESSION_RUN", "").strip().lower() in TRUTHY


def registry_path(root: Path | None = None) -> Path:
    """Return the on-disk session registry file path."""
    return (root or state_dir()) / REGISTRY_NAME


def registry_lock_path(root: Path | None = None) -> Path:
    """Return the lock file used while mutating the session registry."""
    return (root or state_dir()) / REGISTRY_LOCK_NAME


def _iso_now() -> str:
    """Return the current UTC time as an ISO-8601 timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _feature_label_path(root: Path, project_path: str, feature_key: str = "") -> Path:
    """Map a project/session scope to its cached feature-label file path."""
    project_identity = (project_path or "").strip()
    session_identity = (feature_key or "").strip()
    identity = (
        f"{project_identity}\0{session_identity}"
        if session_identity
        else project_identity
    )
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return root / "feature-label" / f"{key}.txt"


def store_task_category(root: Path, project_path: str, feature_key: str, category: str) -> None:
    """Save classification beside the session label without changing spoken text.
    Parameters: root - state directory; project_path - launch checkout; feature_key - session identity; category - model classification.
    Returns: None.
    """
    print(f"root={root} project_path={project_path} feature_key={feature_key} category={category}", file=sys.stderr)
    if feature_key and category:
        path = _feature_label_path(root, project_path, feature_key).with_suffix(".category")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{os.getpid()}.category.tmp")
            temporary.write_text(category, encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            report_failure(f"Category cache unavailable: {exc}")
    print(None, file=sys.stderr)


def read_task_category(root: Path, project_path: str, feature_key: str) -> str:
    """Read the session category without falling back to another task.
    Parameters: root - state directory; project_path - launch checkout; feature_key - session identity.
    Returns: cached category or an empty string.
    """
    print(f"root={root} project_path={project_path} feature_key={feature_key}", file=sys.stderr)
    result = ""
    if feature_key:
        path = _feature_label_path(root, project_path, feature_key).with_suffix(".category")
        try:
            result = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            pass
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def read_feature_label(
    project_path: str,
    feature_key: str = "",
    root: Path | None = None,
) -> str:
    """Read a cached feature label, expiring only legacy project-wide rows."""
    try:
        path = _feature_label_path(root or state_dir(), project_path, feature_key)
        if not path.is_file():
            return ""
        if not feature_key and (
            time.time() - path.stat().st_mtime
        ) > FEATURE_LABEL_TTL_SECONDS:
            return ""
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("feature label read failed project=%s: %s", project_path, exc)
        return ""


def resolve_summary_label(
    project_path: str,
    kind: str,
    feature_key: str = "",
    raw_prompt: str = "",
    root: Path | None = None,
) -> str:
    """Resolve a session label without exposing an unsummarized prompt.

    Returns the cached AI label when available; otherwise returns ``Task`` when
    OpenRouter is configured or ``(<kind>)`` when OpenRouter is not configured.

    Parameters: project_path - launch project; kind - agent kind; feature_key - session scope; raw_prompt - original prompt; root - optional state directory.
    Returns: cached AI label, neutral placeholder, or agent-kind fallback label.
    """
    print(f"project_path={project_path} kind={kind} feature_key={feature_key} raw_prompt={raw_prompt} root={root}", file=sys.stderr)
    result = read_feature_label(project_path, feature_key, root=root) or fallback_session_label(kind)
    print(result, file=sys.stderr)
    return result


def _empty_registry() -> dict[str, Any]:
    """Return a fresh, empty session registry document."""
    return {"sessions": {}}


def normalize_legacy_launch_env(env: dict[str, Any] | None) -> dict[str, Any]:
    """Backfill renamed ``ACC_*`` keys from legacy ``CODEX_AGENT_*`` / ``AGENT_COMMAND_CENTER_*`` entries.

    Parameters: env - persisted launch_env or live process environment mapping.
    Returns: shallow copy with missing ``ACC_*`` keys populated from legacy names.
    """
    print(f"env_keys={len(env) if isinstance(env, dict) else 0}", file=sys.stderr)
    if not isinstance(env, dict):
        result: dict[str, Any] = {}
        print("normalized_keys=0", file=sys.stderr)
        return result
    result = dict(env)
    for key, value in env.items():
        if not isinstance(key, str) or value in (None, ""):
            continue
        if key == "CODEX_AGENT_PROJECT_NAME":
            target = "ACC_AGENT_PROJECT_NAME"
        elif key.startswith("CODEX_AGENT_"):
            target = "ACC_" + key[len("CODEX_AGENT_"):]
        elif key.startswith("AGENT_COMMAND_CENTER_"):
            target = "ACC_" + key[len("AGENT_COMMAND_CENTER_"):]
        else:
            continue
        if not result.get(target):
            result[target] = value
    print(f"normalized_keys={len(result)}", file=sys.stderr)
    return result


def normalize_session_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of a registry row with legacy ``launch_env`` keys normalized.

    Parameters: entry - raw session registry row dictionary.
    Returns: copied row whose ``launch_env`` exposes ``ACC_*`` keys for pre-rename sessions.
    """
    print(f"entry_id={entry.get('id') if isinstance(entry, dict) else None}", file=sys.stderr)
    result = dict(entry)
    if isinstance(result.get("launch_env"), dict):
        result["launch_env"] = normalize_legacy_launch_env(result["launch_env"])
    print(f"normalized_id={result.get('id')}", file=sys.stderr)
    return result


@contextmanager
def locked_registry(root: Path | None = None):
    """Yield the session registry while holding an exclusive file lock."""
    base = root or state_dir()
    base.mkdir(parents=True, exist_ok=True)
    path = registry_path(base)
    lock_path = registry_lock_path(base)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = _empty_registry()
            else:
                data = _empty_registry()
            data.setdefault("sessions", {})
            yield data
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(path)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


@log_call(logger)
def build_tmux_session_name(kind: str, session_id: str) -> str:
    """Return a predictable tmux session name for one registry entry."""
    slug = "".join(ch for ch in session_id if ch.isalnum())[:12] or "session"
    return f"acc-{kind}-{slug}"


@log_call(logger)
def live_tmux_session_names() -> set[str]:
    """Return every live tmux session name using one tmux call.

    Parameters: none.
    Returns: exact session names, or an empty set when tmux is unavailable.
    """
    print("parameters=none", file=sys.stderr)
    names: set[str] = set()
    if shutil.which("tmux"):
        try:
            response = subprocess.run(
                ["tmux", "list-sessions", "-F", "#{session_name}"],
                check=False, capture_output=True, text=True,
            )
            if response.returncode == 0:
                names = set((response.stdout or "").splitlines())
        except OSError as exc:
            logger.warning("tmux list-sessions failed: %s", exc)
    print(f"names={len(names)}", file=sys.stderr)
    return names


@log_call(logger)
def tmux_has_session(name: str) -> bool:
    """Return whether a tmux session with ``name`` exists."""
    if not shutil.which("tmux"):
        return False
    try:
        result = subprocess.run(
            ["tmux", "has-session", "-t", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux has-session failed name=%s: %s", name, exc)
        return False
    return result.returncode == 0


def tmux_pane_cwd(tmux_name: str) -> str:
    """Return the live pane cwd for ``tmux_name``, or empty when unavailable.

    This is the ground truth for "where is the agent shell" — stronger than
    Grok chat path mentions or stale transcript cwds after the pane returned
    to the main checkout.
    """
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "-t", name, "#{pane_current_path}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.debug("tmux pane cwd probe failed session=%s: %s", name, exc)
        return ""
    if result.returncode != 0:
        return ""
    return " ".join((result.stdout or "").split())
