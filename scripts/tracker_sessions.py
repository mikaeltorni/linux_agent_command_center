#!/usr/bin/env python3
"""Agent session registry and tmux-wrap helpers for Agent Command Center.

Persists launched agent runs as attachable tmux sessions under
``CODEX_AGENT_TRACKER_STATE_DIR/sessions/registry.json``. The registry stores the
OpenRouter-generated prompt summary (from the feature-label cache), project path,
agent kind, tmux session name, and open/attach timestamps.

Usage (via codex-agent-tracker):
    agent-command-center sessions list --plain
    agent-command-center sessions browse
    agent-command-center sessions attach <session-id>
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import termios
import time
import tty
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

SESSION_KINDS = frozenset({"codex", "claude", "cline", "qwen", "grok", "openrouter", "nvidia"})
FEATURE_LABEL_TTL_SECONDS = 2 * 60 * 60
REGISTRY_NAME = "sessions/registry.json"
REGISTRY_LOCK_NAME = "sessions/registry.lock"
TRUTHY = frozenset({"1", "true", "yes", "y", "on"})


def state_dir() -> Path:
    """Return the tracker state directory from the environment."""
    return Path(
        os.environ.get(
            "CODEX_AGENT_TRACKER_STATE_DIR",
            Path.home() / ".local/state/codex-agent-tracker",
        )
    )


def sessions_enabled() -> bool:
    """Return whether fresh launches should be wrapped in dedicated tmux sessions."""
    raw = os.environ.get("AGENT_COMMAND_CENTER_SESSIONS", "").strip().lower()
    return raw in TRUTHY


def session_run_active() -> bool:
    """Return whether the current process is executing inside a wrapped session."""
    return os.environ.get("AGENT_COMMAND_CENTER_SESSION_RUN", "").strip().lower() in TRUTHY


def registry_path(root: Path | None = None) -> Path:
    """Return the on-disk session registry file path."""
    return (root or state_dir()) / REGISTRY_NAME


def registry_lock_path(root: Path | None = None) -> Path:
    """Return the lock file used while mutating the session registry."""
    return (root or state_dir()) / REGISTRY_LOCK_NAME


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _feature_label_path(root: Path, project_path: str, feature_key: str = "") -> Path:
    project_identity = (project_path or "").strip()
    session_identity = (feature_key or "").strip()
    identity = (
        f"{project_identity}\0{session_identity}"
        if session_identity
        else project_identity
    )
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return root / "feature-label" / f"{key}.txt"


@log_call(logger)
def read_feature_label(
    project_path: str,
    feature_key: str = "",
    root: Path | None = None,
) -> str:
    """Read the cached OpenRouter feature label for a project/session scope."""
    try:
        path = _feature_label_path(root or state_dir(), project_path, feature_key)
        if not path.is_file():
            return ""
        if (time.time() - path.stat().st_mtime) > FEATURE_LABEL_TTL_SECONDS:
            return ""
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("feature label read failed project=%s: %s", project_path, exc)
        return ""


@log_call(logger)
def resolve_summary_label(
    project_path: str,
    kind: str,
    feature_key: str = "",
    raw_prompt: str = "",
    root: Path | None = None,
) -> str:
    """Resolve the human-facing summary label for a session list row."""
    label = read_feature_label(project_path, feature_key, root=root)
    if label:
        return label
    prompt = " ".join((raw_prompt or "").split())
    if prompt:
        return f"RAW:{prompt[:120]}"
    return f"({kind})"


def _empty_registry() -> dict[str, Any]:
    return {"sessions": {}}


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


@log_call(logger)
def record_session(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    summary: str,
    tmux_name: str,
    session_id: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Create or replace a registry entry for a wrapped launch."""
    session_id = session_id or uuid.uuid4().hex
    stamp = _iso_now()
    entry = {
        "id": session_id,
        "kind": kind,
        "summary": summary,
        "project_path": project_path,
        "project_name": project_name,
        "tmux_name": tmux_name,
        "created_at": stamp,
        "last_opened_at": stamp,
    }
    with locked_registry(root) as data:
        data["sessions"][session_id] = entry
    logger.info(
        "session recorded id=%s kind=%s tmux=%s project=%s",
        session_id,
        kind,
        tmux_name,
        project_path,
    )
    return entry


@log_call(logger)
def touch_last_opened(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Update ``last_opened_at`` for one registry entry."""
    with locked_registry(root) as data:
        entry = data["sessions"].get(session_id)
        if not entry:
            return None
        entry["last_opened_at"] = _iso_now()
        data["sessions"][session_id] = entry
        return dict(entry)


@log_call(logger)
def list_sessions(root: Path | None = None) -> list[dict[str, Any]]:
    """Return registry entries sorted by ``last_opened_at`` descending."""
    with locked_registry(root) as data:
        rows = [dict(item) for item in data.get("sessions", {}).values()]
    rows.sort(key=lambda item: str(item.get("last_opened_at") or ""), reverse=True)
    return rows


@log_call(logger)
def get_session(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return one registry entry by id."""
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(session_id)
        return dict(entry) if entry else None


def format_last_opened(value: str) -> str:
    """Render an ISO timestamp for terminal display."""
    text = (value or "").strip()
    if not text:
        return "unknown"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def format_plain_row(entry: dict[str, Any]) -> str:
    """Format one session row for ``sessions list --plain`` output."""
    summary = str(entry.get("summary") or "")
    project = str(entry.get("project_path") or "")
    opened = str(entry.get("last_opened_at") or "")
    kind = str(entry.get("kind") or "")
    tmux_name = str(entry.get("tmux_name") or "")
    return "\t".join([summary, project, opened, kind, tmux_name, str(entry.get("id") or "")])


def format_display_row(entry: dict[str, Any]) -> str:
    """Format one session row for interactive browsing."""
    summary = str(entry.get("summary") or "(no summary)")
    project = str(entry.get("project_name") or entry.get("project_path") or "")
    opened = format_last_opened(str(entry.get("last_opened_at") or ""))
    kind = str(entry.get("kind") or "")
    alive = "live" if tmux_has_session(str(entry.get("tmux_name") or "")) else "gone"
    return f"{opened}  [{kind}/{alive}]  {project}  —  {summary}"


@log_call(logger)
def attach_tmux_session(tmux_name: str) -> int:
    """Replace the current process with ``tmux attach``."""
    if not shutil.which("tmux"):
        print("tmux is not installed.", file=sys.stderr)
        return 1
    if not tmux_has_session(tmux_name):
        print(f"tmux session '{tmux_name}' no longer exists.", file=sys.stderr)
        return 1
    logger.info("attaching tmux session=%s", tmux_name)
    os.execvp("tmux", ["tmux", "attach", "-t", tmux_name])
    return 127


@log_call(logger)
def attach_session(session_id: str, root: Path | None = None) -> int:
    """Attach to a recorded session, updating ``last_opened_at`` first."""
    entry = get_session(session_id, root=root)
    if not entry:
        print(f"Unknown session id: {session_id}", file=sys.stderr)
        return 1
    touch_last_opened(session_id, root=root)
    return attach_tmux_session(str(entry.get("tmux_name") or ""))


def _read_key() -> str:
    """Read a single key or escape sequence from the TTY."""
    if not sys.stdin.isatty():
        return ""
    fd = sys.stdin.fileno()
    try:
        old = termios.tcgetattr(fd)
    except termios.error:
        return ""
    try:
        tty.setraw(fd)
        ch = os.read(fd, 1)
        if ch == b"\x1b":
            rest = b""
            for _ in range(2):
                readable, _, _ = select.select([fd], [], [], 0.05)
                if not readable:
                    break
                rest += os.read(fd, 1)
            return (ch + rest).decode("utf-8", "replace")
        if ch in {b"\r", b"\n"}:
            return "\n"
        if ch == b"\x03":
            raise KeyboardInterrupt
        return ch.decode("utf-8", "replace")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


@log_call(logger)
def browse_sessions_interactive(
    rows: list[dict[str, Any]],
    attach_fn: Callable[[str], int] | None = None,
) -> int:
    """Arrow-key browser for recorded sessions; Enter attaches, q cancels."""
    if not rows:
        print("No agent sessions recorded yet.")
        return 0
    if not sys.stdin.isatty():
        for entry in rows:
            print(format_plain_row(entry))
        return 0
    attach = attach_fn or attach_session
    index = 0
    while True:
        sys.stdout.write("\033[2J\033[H")
        print("Agent sessions (↑/↓, Enter attach, q quit)")
        print()
        for offset, entry in enumerate(rows):
            marker = ">" if offset == index else " "
            print(f"{marker} {format_display_row(entry)}")
        sys.stdout.flush()
        try:
            key = _read_key()
        except KeyboardInterrupt:
            print()
            return 0
        if key in {"q", "Q", "\x1b"}:
            print()
            return 0
        if key in {"\n", "\r"}:
            print()
            return attach(str(rows[index].get("id") or ""))
        if key in {"\x1b[A", "k"}:
            index = (index - 1) % len(rows)
        elif key in {"\x1b[B", "j"}:
            index = (index + 1) % len(rows)


@log_call(logger)
def wrap_launch_in_tmux(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    env: dict[str, str],
    command: list[str],
    summary: str,
    tracker_executable: str,
    log_fn: Callable[[str], None] | None = None,
    root: Path | None = None,
) -> int:
    """Create a detached tmux session for an agent launch and attach to it.

    Spawns ``tracker_executable session-exec`` inside tmux so Claude/Cline/Grok
    lifecycle tracking still runs in the session process. The wrapper process
    replaces itself with ``tmux attach`` on success.
    """
    _log = log_fn or (lambda _message: None)
    if not shutil.which("tmux"):
        _log("sessions enabled but tmux missing; falling back to direct exec")
        return 2
    session_id = uuid.uuid4().hex
    tmux_name = build_tmux_session_name(kind, session_id)
    while tmux_has_session(tmux_name):
        session_id = uuid.uuid4().hex
        tmux_name = build_tmux_session_name(kind, session_id)
    record_session(
        kind=kind,
        project_path=project_path,
        project_name=project_name,
        summary=summary,
        tmux_name=tmux_name,
        session_id=session_id,
        root=root,
    )
    inner = [
        tracker_executable,
        "session-exec",
        "--kind",
        kind,
        "--project",
        project_path,
        "--env-json",
        json.dumps(env, sort_keys=True),
        "--",
        *command,
    ]
    _log(f"tmux new-session -d -s {tmux_name} -c {project_path} {' '.join(shlex.quote(p) for p in inner)}")
    try:
        result = subprocess.run(
            ["tmux", "new-session", "-d", "-s", tmux_name, "-c", project_path, *inner],
            check=False,
        )
    except OSError as exc:
        _log(f"tmux new-session failed: {exc}")
        print(f"Failed to create tmux session: {exc}", file=sys.stderr)
        return 1
    if result.returncode != 0:
        _log(f"tmux new-session failed rc={result.returncode}")
        print(
            f"Failed to create tmux session '{tmux_name}' (exit {result.returncode}).",
            file=sys.stderr,
        )
        return result.returncode
    touch_last_opened(session_id, root=root)
    print(f"Attached to agent session '{tmux_name}'. Detach with Ctrl-b d.", file=sys.stderr)
    return attach_tmux_session(tmux_name)