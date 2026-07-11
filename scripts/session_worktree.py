#!/usr/bin/env python3
"""Resolve the latest linked Git worktree used by a recorded agent session.

Codex records each tool call's working directory in its rollout JSONL, while
the native TUI keeps the launch directory for its built-in status fields. This
module bridges those two sources when ACC reopens a session: it accepts only a
directory that resolves to one of the repository's registered Git worktrees.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

_WORKDIR_JSON_RE = re.compile(r'"workdir"\s*:\s*"((?:\\.|[^"\\])*)"')
_WORKDIR_SOURCE_RE = re.compile(r"\bworkdir\s*:\s*['\"]([^'\"]+)['\"]")


def _session_files(session_id: str, codex_home: str) -> list[Path]:
    """Return rollout files for ``session_id``, newest first."""
    if not session_id or not codex_home:
        return []
    root = Path(codex_home).expanduser() / "sessions"
    if not root.is_dir():
        return []
    try:
        files = list(root.rglob(f"*{session_id}.jsonl"))
        return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError as exc:
        logger.warning("session rollout scan failed id=%s: %s", session_id, exc)
        return []


def _decode_json_string(value: str) -> str:
    """Decode a JSON-escaped string captured from a rollout payload."""
    try:
        decoded = json.loads(f'"{value}"')
    except (TypeError, ValueError):
        return value
    return decoded if isinstance(decoded, str) else value


def _workdirs_from_value(value: Any) -> Iterable[str]:
    """Yield workdir values from structured or source-code tool payloads."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"workdir", "working_directory"} and isinstance(child, str):
                yield child
            yield from _workdirs_from_value(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _workdirs_from_value(child)
        return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None and parsed != value:
        yield from _workdirs_from_value(parsed)
    for match in _WORKDIR_JSON_RE.finditer(value):
        yield _decode_json_string(match.group(1))
    for match in _WORKDIR_SOURCE_RE.finditer(value):
        yield match.group(1)


def _rollout_workdirs(session_files: Iterable[Path]) -> Iterable[str]:
    """Yield tool-call workdirs in transcript order."""
    for path in reversed(list(session_files)):
        try:
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    yield from _workdirs_from_value(record)
        except OSError as exc:
            logger.warning("session rollout read failed path=%s: %s", path, exc)


def _git_root(path: Path) -> Path | None:
    """Return the Git worktree root containing ``path`` when available."""
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("git root lookup failed path=%s: %s", path, exc)
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        return Path(result.stdout.strip()).resolve()
    except OSError:
        return None


def _linked_worktree_roots(project_path: Path) -> set[Path]:
    """Return registered worktree roots for the repository at ``project_path``."""
    try:
        result = subprocess.run(
            ["git", "-C", str(project_path), "worktree", "list", "--porcelain"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("git worktree list failed project=%s: %s", project_path, exc)
        return set()
    roots: set[Path] = set()
    for line in result.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        try:
            roots.add(Path(line.removeprefix("worktree ")).resolve())
        except OSError:
            continue
    return roots


@log_call(logger)
def latest_worktree_for_session(
    session_id: str,
    project_path: str,
    codex_home: str,
) -> str:
    """Return the latest valid linked worktree used by a session.

    Args:
        session_id: Native Codex session UUID recorded by ACC.
        project_path: Original repository root recorded for the ACC launch.
        codex_home: Codex home containing the session rollout files.

    Returns:
        An absolute linked-worktree path, falling back to ``project_path`` when
        the transcript has no valid worktree or cannot be read.
    """
    fallback = Path(project_path).expanduser()
    try:
        fallback = fallback.resolve()
    except OSError:
        pass
    linked = _linked_worktree_roots(fallback)
    if not linked:
        return str(fallback)
    selected = fallback if fallback in linked else None
    for raw_workdir in _rollout_workdirs(_session_files(session_id, codex_home)):
        candidate = Path(raw_workdir).expanduser()
        if not candidate.is_absolute():
            candidate = fallback / candidate
        try:
            candidate_root = _git_root(candidate)
        except OSError:
            candidate_root = None
        if candidate_root in linked:
            selected = candidate_root
    if selected is None:
        return str(fallback)
    return str(selected)
