"""scripts/session_worktree.py — grok slice.
"""
from __future__ import annotations


import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable




def _grok_sessions_root(grok_home: str = "") -> Path:
    """Return the Grok ``sessions`` directory under ``GROK_HOME``."""
    home = Path(grok_home or os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser()
    return home / "sessions"


def grok_recovery_turn_state(session_id: str, grok_home: str, requested_ns: int, boot_ns: int) -> tuple[str, int]:
    """Read the latest pre-boot turn of the exact Grok conversation.

    Parameters: session_id - native conversation id; grok_home - saved runtime home;
        requested_ns - ACC turn receipt time; boot_ns - current boot time.
    Returns: open, shutdown, interrupted or empty state, plus the end epoch in
        nanoseconds when interrupted and zero otherwise.
    """
    print(f"session_id={session_id} grok_home={grok_home} requested_ns={requested_ns} "
          f"boot_ns={boot_ns}", file=sys.stderr)
    from acc_runtime_history import timed_records, timestamp

    result = ("", 0)
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id):
        print(result, file=sys.stderr)
        return result
    try:
        files = list(_grok_sessions_root(grok_home).glob(f"*/{session_id}/events.jsonl"))
        if len(files) != 1:
            print(result, file=sys.stderr)
            return result
        markers = (b'"turn_started"', b'"turn_ended"', b'"phase_changed"')
        started = None
        ended = {}
        waiting = False
        for record in timed_records(files[0], markers):
            event = record.get("type")
            if event == "turn_started":
                started = timestamp(record.get("ts")) if record.get("session_id") == session_id else None
                ended = {}
                waiting = False
            elif started is not None and not ended:
                if event == "phase_changed":
                    waiting = record.get("phase") == "permission_prompt"
                elif event == "turn_ended":
                    ended = record
    except OSError:
        print(result, file=sys.stderr)
        return result
    if started is not None and started * 1_000_000_000 < boot_ns and not waiting:
        if not ended:
            result = ("open", 0)
        else:
            ended_at = timestamp(ended.get("ts"))
            cancellation = ended.get("cancellation_context")
            if (ended_at is not None and started <= ended_at
                    and requested_ns <= ended_at * 1_000_000_000 < boot_ns):
                if (ended.get("outcome") == "cancelled" and isinstance(cancellation, dict)
                        and cancellation.get("trigger") == "shutdown"):
                    result = ("shutdown", 0)
                elif ended.get("outcome") == "interrupted":
                    result = ("interrupted", int(ended_at * 1_000_000_000))
    print(result, file=sys.stderr)
    return result


def _grok_parent_session_ids(session_id: str, grok_home: str = "") -> list[str]:
    """Return parent Grok session ids that list ``session_id`` as a subagent.

    Goal launches store plan-writer and other workers under
    ``<parent>/subagents/<child>/`` with ``meta.json`` naming
    ``parent_session_id``. ACC often binds the child id as
    ``runtime_session_id`` while implementer tool activity lives on the parent.

    Args:
        session_id: Candidate Grok runtime/session id (often a subagent).
        grok_home: Optional Grok home override (tests / alternate installs).

    Returns:
        Deduplicated parent session ids, oldest parent directory first when
        multiple parents are found (should be rare).
    """
    if not session_id:
        return []
    root = _grok_sessions_root(grok_home)
    if not root.is_dir():
        return []
    parents: list[str] = []
    seen: set[str] = set()
    try:
        # Layout: sessions/<urlencoded-cwd>/<parent>/subagents/<child>/meta.json
        for meta_path in root.glob(f"**/subagents/{session_id}/meta.json"):
            parent_id = ""
            try:
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError) as exc:
                logger.debug(
                    "grok subagent meta read failed path=%s: %s", meta_path, exc
                )
                payload = None
            if isinstance(payload, dict):
                parent_id = str(payload.get("parent_session_id") or "").strip()
            if not parent_id:
                # ``.../<parent>/subagents/<child>/meta.json``
                parent_id = meta_path.parent.parent.parent.name
            if parent_id and parent_id != session_id and parent_id not in seen:
                seen.add(parent_id)
                parents.append(parent_id)
    except OSError as exc:
        logger.warning(
            "grok parent session scan failed id=%s: %s", session_id, exc
        )
    return parents


def _grok_related_session_ids(session_id: str, grok_home: str = "") -> list[str]:
    """Return ``session_id`` plus parent goal sessions that spawned it.

    Args:
        session_id: Bound ACC runtime session id for a Grok launch.
        grok_home: Optional Grok home override.

    Returns:
        Session ids to scan for structured tool worktree evidence, with the
        bound id first and each discovered parent afterward.
    """
    sid = (session_id or "").strip()
    if not sid:
        return []
    related = [sid]
    for parent_id in _grok_parent_session_ids(sid, grok_home):
        if parent_id not in related:
            related.append(parent_id)
    return related


def _grok_history_file(session_dir: Path) -> Path | None:
    """Return the preferred structured history file under ``session_dir``."""
    updates = session_dir / "updates.jsonl"
    if updates.is_file():
        return updates
    chat_history = session_dir / "chat_history.jsonl"
    if chat_history.is_file():
        return chat_history
    return None


def _grok_session_files(session_id: str, grok_home: str = "") -> list[Path]:
    """Return structured Grok history files for a session and its parents.

    Grok keeps per-session stores under
    ``~/.grok/sessions/<urlencoded-launch-dir>/<session-id>/``. Worktree paths
    appear inside tool-call payload text rather than in a dedicated cwd field.
    ``updates.jsonl`` is preferred because it distinguishes tool input from
    output; older sessions fall back to ``chat_history.jsonl``. Reading both
    would double-count every modern tool call.

    When ``session_id`` is a subagent (ACC often captures plan-writer ids),
    parent implementer transcripts are included so linked-worktree tool
    activity still drives title assignment.

    Args:
        session_id: Grok runtime session id recorded by ACC.
        grok_home: Optional Grok home override (tests / alternate installs).

    Returns:
        History files ordered by mtime ascending (oldest first).
    """
    if not session_id:
        return []
    root = _grok_sessions_root(grok_home)
    if not root.is_dir():
        return []
    files: list[Path] = []
    seen: set[Path] = set()
    try:
        for related_id in _grok_related_session_ids(session_id, grok_home):
            # Top-level only: ``sessions/<encoded-launch-dir>/<id>/``.
            # Nested ``.../subagents/<id>/`` holds metadata, not history.
            for session_dir in root.glob(f"*/{related_id}"):
                history = _grok_history_file(session_dir)
                if history is None or history in seen:
                    continue
                seen.add(history)
                files.append(history)
                if related_id != session_id:
                    logger.debug(
                        "grok worktree scan includes parent session id=%s parent=%s file=%s",
                        session_id,
                        related_id,
                        history,
                    )
        return sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("grok session scan failed id=%s: %s", session_id, exc)
        return []


def _jsonl_records(files: Iterable[Path], *, tail_only: bool) -> Iterable[dict[str, Any]]:
    """Yield JSON-object records from ``files`` in provider order.

    Args:
        files: Provider transcript paths ordered oldest first.
        tail_only: Read bounded file tails after the process's cold full scan.
    """
    for path in files:
        try:
            lines: Iterable[str]
            if tail_only:
                lines = _tail_lines(path)
            else:
                lines = path.open(encoding="utf-8")
            try:
                for line in lines:
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(record, dict):
                        yield record
            finally:
                close = getattr(lines, "close", None)
                if close is not None:
                    close()
        except OSError as exc:
            logger.warning("provider transcript read failed path=%s: %s", path, exc)
