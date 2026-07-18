#!/usr/bin/env python3
"""Resolve the latest linked Git worktree used by a recorded agent session.

Codex records each tool call's working directory in its rollout JSONL, while
the native TUI keeps the launch directory for its built-in status fields. This
module bridges those two sources when ACC reopens a session: it accepts only a
directory that resolves to one of the repository's registered Git worktrees.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

_WORKDIR_JSON_RE = re.compile(r'"workdir"\s*:\s*"((?:\\.|[^"\\])*)"')
_WORKDIR_SOURCE_RE = re.compile(r"\bworkdir\s*:\s*['\"]([^'\"]+)['\"]")
_CWD_JSON_RE = re.compile(r'"cwd"\s*:\s*"((?:\\.|[^"\\])*)"')
_ABS_PATH_RE = re.compile(r"/[\w.][\w.@%+/-]*")

# Tail window per transcript file for the periodic claude/grok scans. The live
# cwd repeats on nearly every record, so a bounded read finds it cheaply even
# in multi-megabyte transcripts.
_TAIL_BYTES = 262_144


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
    # Prefer the latest *non-main* linked worktree. Main is always linked to
    # itself; counting every later main-repo path as "latest" made Grok/Codex
    # titles flap back from a real ``…-wt-…`` worktree to the launch checkout.
    selected_other: Path | None = None
    saw_main = fallback in linked
    for raw_workdir in _rollout_workdirs(_session_files(session_id, codex_home)):
        candidate = Path(raw_workdir).expanduser()
        if not candidate.is_absolute():
            candidate = fallback / candidate
        try:
            candidate_root = _git_root(candidate)
        except OSError:
            candidate_root = None
        if candidate_root not in linked:
            continue
        if candidate_root == fallback:
            saw_main = True
            continue
        selected_other = candidate_root
    if selected_other is not None:
        return str(selected_other)
    if saw_main or fallback in linked:
        return str(fallback)
    return str(fallback)


def _tail_lines(path: Path, max_bytes: int = _TAIL_BYTES) -> list[str]:
    """Return the trailing lines of ``path`` bounded to ``max_bytes``."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > max_bytes:
                stream.seek(size - max_bytes)
                stream.readline()  # drop the partial first line
            data = stream.read(max_bytes)
    except OSError as exc:
        logger.warning("transcript tail read failed path=%s: %s", path, exc)
        return []
    return data.decode("utf-8", errors="replace").splitlines()


def _claude_session_files(session_id: str, claude_home: str = "") -> list[Path]:
    """Return Claude Code transcript files for ``session_id``, oldest first.

    Claude Code stores one JSONL transcript per session under
    ``~/.claude/projects/<cwd-slug>/<session-id>.jsonl`` (``CLAUDE_CONFIG_DIR``
    overrides the home). Every record carries the session's live ``cwd``.
    """
    if not session_id:
        return []
    home = Path(
        claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    ).expanduser()
    root = home / "projects"
    if not root.is_dir():
        return []
    try:
        files = list(root.glob(f"*/{session_id}.jsonl"))
        return sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("claude transcript scan failed id=%s: %s", session_id, exc)
        return []


def _grok_session_files(session_id: str, grok_home: str = "") -> list[Path]:
    """Return Grok session history files for ``session_id``, oldest first.

    Grok keeps per-session stores under
    ``~/.grok/sessions/<urlencoded-launch-dir>/<session-id>/``. Worktree paths
    appear inside tool-call payload text (``chat_history.jsonl`` and
    ``updates.jsonl``) rather than in a dedicated cwd field.
    """
    if not session_id:
        return []
    home = Path(grok_home or os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser()
    root = home / "sessions"
    if not root.is_dir():
        return []
    files: list[Path] = []
    try:
        for session_dir in root.glob(f"*/{session_id}"):
            for name in ("chat_history.jsonl", "updates.jsonl"):
                candidate = session_dir / name
                if candidate.is_file():
                    files.append(candidate)
        return sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("grok session scan failed id=%s: %s", session_id, exc)
        return []


def _transcript_candidates(files: Iterable[Path], pattern: re.Pattern[str]) -> Iterable[str]:
    """Yield decoded path candidates from transcript tails in record order."""
    for path in files:
        for line in _tail_lines(path):
            for match in pattern.finditer(line):
                yield _decode_json_string(match.group(1) if pattern.groups else match.group(0))


def _worktree_root_containing(candidate: Path, linked: set[Path]) -> Path | None:
    """Return the linked worktree root containing ``candidate``, if any."""
    try:
        resolved = candidate.expanduser().resolve()
    except OSError:
        return None
    for root in (resolved, *resolved.parents):
        if root in linked:
            return root
    return None


@log_call(logger)
def latest_worktree_for_kind(
    kind: str,
    session_id: str,
    project_path: str,
    codex_home: str = "",
) -> str:
    """Return the latest valid linked worktree for any tracked agent kind.

    Codex-style agents resolve through their rollout files, Claude sessions
    through the per-record ``cwd`` of their Claude Code transcript, and Grok
    sessions through validated absolute paths inside their history payloads.
    Candidates count only when they resolve into a registered linked worktree
    of the launch repository, so incidental path mentions cannot hijack the
    title.

    Args:
        kind: ACC agent kind (``codex``, ``claude``, ``grok``, ...).
        session_id: Runtime session id recorded for the ACC launch.
        project_path: Original repository root recorded for the ACC launch.
        codex_home: Codex home for codex-style kinds; unused otherwise.

    Returns:
        An absolute worktree path, falling back to ``project_path`` when no
        valid worktree is found in the session's records.
    """
    normalized = (kind or "").strip().lower()
    if normalized == "claude":
        files = _claude_session_files(session_id)
        candidates = _transcript_candidates(files, _CWD_JSON_RE)
    elif normalized == "grok":
        files = _grok_session_files(session_id)
        candidates = _transcript_candidates(files, _ABS_PATH_RE)
    else:
        return latest_worktree_for_session(session_id, project_path, codex_home)
    fallback = Path(project_path).expanduser()
    try:
        fallback = fallback.resolve()
    except OSError:
        pass
    linked = _linked_worktree_roots(fallback)
    if not linked:
        return str(fallback)
    # Claude cwd records are sequential and accurate (last non-main wins).
    # Grok only has free-form absolute paths in chat/tool payloads, so a single
    # mention of another worktree (e.g. from ``git worktree list``) must not
    # stick: require the most frequent non-main root with enough hits.
    other_counts: Counter[Path] = Counter()
    main_hits = 0
    last_other: Path | None = None
    for raw in candidates:
        root = _worktree_root_containing(Path(raw), linked)
        if root is None:
            continue
        if root == fallback:
            main_hits += 1
            continue
        other_counts[root] += 1
        last_other = root
    if normalized == "grok":
        if other_counts:
            best_root, best_hits = other_counts.most_common(1)[0]
            # At least two hits, and not dominated by main-repo path noise.
            if best_hits >= 2 and best_hits >= max(2, main_hits // 20):
                logger.info(
                    "grok worktree pick id=%s root=%s hits=%s main_hits=%s",
                    session_id,
                    best_root,
                    best_hits,
                    main_hits,
                )
                return str(best_root)
        return str(fallback)
    if last_other is not None:
        return str(last_other)
    return str(fallback)
