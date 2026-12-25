"""scripts/session_worktree.py — latest slice.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from acc_logging_utils import get_logger, log_call
from scan_pass import once_per_pass




@log_call(logger)
def latest_worktree_for_session(
    session_id: str,
    project_path: str,
    codex_home: str,
) -> str:
    """Return the latest valid linked worktree used by a session.

    Codex often keeps tool ``workdir`` on the launch checkout while the exec
    ``cmd`` or apply-patch file path names a nested linked worktree. This
    scan honors those tool *inputs* and ignores command stdout. A later
    main-checkout ``workdir`` does not erase an earlier linked-worktree path.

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
    key = _session_cache_key("codex", session_id, str(fallback), codex_home)
    selected_other = ""
    found_roots: set[str] = set()
    session_files = _session_files(session_id, codex_home)
    # Runtime ids can reach the registry before their transcript file appears.
    # Preserve the cold full scan for the first lookup that has actual input.
    tail_only = _scan_tail_only(key) if session_files else False
    for raw_workdir in _rollout_workdirs(session_files, tail_only=tail_only):
        candidate = Path(raw_workdir).expanduser()
        if not candidate.is_absolute():
            candidate = fallback / candidate
        candidate_root = linked_worktree_root(candidate)
        if candidate_root:
            selected_other = candidate_root
            found_roots.add(candidate_root)
    _remember_all_worktrees(key, found_roots)
    if selected_other:
        return _remember_worktree(key, selected_other, source="codex-tool-input")
    cached = _cached_worktree(key)
    if cached:
        return cached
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


@once_per_pass(lambda session_id, claude_home="": (session_id, claude_home))
def _claude_session_files(session_id: str, claude_home: str = "") -> list[Path]:
    """Return Claude Code transcript files for ``session_id`` and its subagents, oldest first.

    Parameters: session_id - Claude runtime session id; claude_home - optional Claude config home override.
    Returns: sorted list of main and subagent JSONL transcript paths.
    """
    print(f"session_id={session_id} claude_home={claude_home}", file=sys.stderr)
    if not session_id:
        result: list[Path] = []
        print(result, file=sys.stderr)
        return result
    home = Path(
        claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    ).expanduser()
    root = home / "projects"
    if not root.is_dir():
        result = []
        print(result, file=sys.stderr)
        return result
    try:
        files = list(root.glob(f"*/{session_id}.jsonl")) + list(
            root.glob(f"*/{session_id}/subagents/*.jsonl")
        )
        result = sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("claude transcript scan failed id=%s: %s", session_id, exc)
        result = []
    print(result, file=sys.stderr)
    return result
