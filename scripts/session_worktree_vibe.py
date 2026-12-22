"""scripts/session_worktree.py — vibe slice.
"""
from __future__ import annotations


import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable




_VIBE_CHILD_PARENT_CACHE: dict[str, tuple[int, int, tuple[str, ...]]] = {}


def _vibe_child_parents(child_dir: Path) -> tuple[str, ...]:
    """Read and cache the owning parent/root session ids of one Vibe child-* directory.

    Parameters: child_dir - Vibe unified child session directory.
    Returns: tuple of non-empty parentSessionId and rootSessionId strings.
    """
    print(f"child_dir={child_dir}", file=sys.stderr)
    current_path = child_dir / "CURRENT"
    try:
        stat = current_path.stat()
    except OSError:
        result: tuple[str, ...] = ()
        print(result, file=sys.stderr)
        return result
    cache_key = str(child_dir)
    cached = _VIBE_CHILD_PARENT_CACHE.get(cache_key)
    if cached is not None and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        result = cached[2]
        print(result, file=sys.stderr)
        return result
    parents: list[str] = []
    try:
        pointer = json.loads(current_path.read_text(encoding="utf-8"))
        generation = str(pointer.get("generation") or "")
        if re.fullmatch(r"[0-9]+", generation):
            projection = child_dir / "generations" / generation / "projection-state.json"
            snapshot = json.loads(projection.read_text(encoding="utf-8")).get("snapshot") or {}
            session_meta = snapshot.get("session") if isinstance(snapshot, dict) else None
            if isinstance(session_meta, dict):
                for field in ("parentSessionId", "rootSessionId"):
                    value = str(session_meta.get(field) or "").strip()
                    if value and value not in parents:
                        parents.append(value)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        pass
    result = tuple(parents)
    _VIBE_CHILD_PARENT_CACHE[cache_key] = (stat.st_mtime_ns, stat.st_size, result)
    print(result, file=sys.stderr)
    return result


def _vibe_child_session_dirs(unified_root: Path, session_id: str) -> list[Path]:
    """Find Vibe child-* subagent directories owned by session_id.

    Parameters: unified_root - Vibe logs/session/unified directory;
        session_id - parent Vibe runtime session id.
    Returns: sorted list of child session directories belonging to session_id.
    """
    print(f"unified_root={unified_root} session_id={session_id}", file=sys.stderr)
    matches: list[Path] = []
    try:
        for child_dir in sorted(unified_root.glob("child-*")):
            if child_dir.is_dir() and session_id in _vibe_child_parents(child_dir):
                matches.append(child_dir)
    except OSError as exc:
        logger.warning("vibe child scan failed id=%s: %s", session_id, exc)
    print(matches, file=sys.stderr)
    return matches


def _vibe_session_files(session_id: str, vibe_home: str = "") -> list[Path]:
    """Return Vibe transcript files for ``session_id`` and its child subagents, oldest first.

    Parameters: session_id - Vibe runtime session id recorded by ACC;
        vibe_home - optional Vibe home override (tests / alternate installs).
    Returns: journal and chunk file paths across the session and owned child-* subagents.
    """
    print(f"session_id={session_id} vibe_home={vibe_home}", file=sys.stderr)
    if not session_id:
        result: list[Path] = []
        print(result, file=sys.stderr)
        return result
    home = Path(
        vibe_home or os.environ.get("VIBE_HOME") or Path.home() / ".vibe"
    ).expanduser()
    unified_root = home / "logs" / "session" / "unified"
    root = unified_root / session_id
    dirs: list[Path] = []
    if root.is_dir():
        dirs.append(root)
    if unified_root.is_dir() and not session_id.startswith("child-"):
        dirs.extend(_vibe_child_session_dirs(unified_root, session_id))
    if not dirs:
        result = []
        print(result, file=sys.stderr)
        return result
    files: list[Path] = []
    try:
        for session_dir in dirs:
            section = list((session_dir / "journal").glob("*.jsonl")) + list(
                (session_dir / "chunks").glob("*.json")
            )
            files.extend(sorted(section, key=lambda path: (path.parent.name, path.name)))
    except OSError as exc:
        logger.warning("vibe transcript scan failed id=%s: %s", session_id, exc)
        result = []
        print(result, file=sys.stderr)
        return result
    print(files, file=sys.stderr)
    return files


def _vibe_json_records(files: Iterable[Path], *, tail_only: bool) -> Iterable[dict[str, Any]]:
    """Yield Vibe transcript entries from journal JSONL and chunk JSON files.

    Journal segments are line-delimited action records; chunk files hold one
    JSON array of ``{message: ...}`` entries (possibly pretty-printed), so each
    file is first parsed whole and falls back to line-delimited JSON.

    Args:
        files: Vibe transcript paths ordered oldest first.
        tail_only: Read bounded file tails after the process's cold full scan.

    Yields:
        Decoded journal records and chunk entries as dictionaries.
    """
    for path in files:
        try:
            text = _tail_text(path) if tail_only else path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning("vibe transcript read failed path=%s: %s", path, exc)
            continue
        try:
            whole = json.loads(text)
        except (TypeError, ValueError):
            whole = None
        entries: Iterable[Any]
        if isinstance(whole, list):
            entries = whole
        elif isinstance(whole, dict):
            entries = [whole]
        else:
            entries = [line for line in text.splitlines() if line.strip()]
        for entry in entries:
            if isinstance(entry, str):
                try:
                    entry = json.loads(entry)
                except (TypeError, ValueError):
                    continue
            if isinstance(entry, dict):
                yield entry


_VIBE_NO_REPLAY_WORK = "Interrupted: nothing was left to resume after the restart"
_VIBE_RESTART_INTERRUPTION = "Interrupted after the app server restarted"
_VIBE_INTENTIONAL_STOPS = frozenset({"client interrupt", "approval cancel_turn", "token_limit", "price_limit"})


def vibe_projection_checkpoint(
    session_id: str, vibe_home: str, *, transcript_path: str = "", storage_root: str = "",
) -> tuple[Path, Path] | None:
    """Locate a saved Vibe generation after checking its native conversation identity.

    Parameters: session_id - exact native conversation; vibe_home - Vibe home for the default store;
        transcript_path - path reported by the native session; storage_root - explicit Vibe save directory.
    Returns: native transcript directory and projection file, or None without an exact saved generation.
    """
    print(f"session_id={session_id} vibe_home={vibe_home} transcript_path={transcript_path} "
          f"storage_root={storage_root}", file=sys.stderr)
    result = None
    if re.fullmatch(r"[a-fA-F0-9-]{36}", session_id):
        home = Path(vibe_home or Path.home() / ".vibe").expanduser()
        base = Path(storage_root).expanduser() if storage_root else home / "logs" / "session"
        root = Path(transcript_path) if transcript_path else base.absolute() / "unified" / session_id
        if root.is_absolute() and root.name == session_id:
            try:
                pointer = json.loads((root / "CURRENT").read_text(encoding="utf-8"))
                generation = pointer["generation"]
                if pointer["session_id"] == session_id and re.fullmatch(r"[0-9]+", generation):
                    projection = root / "generations" / generation / "projection-state.json"
                    if projection.is_file():
                        result = root, projection
            except (OSError, UnicodeError, ValueError, TypeError, KeyError):
                pass
    print(result, file=sys.stderr)
    return result


def vibe_turn_recovery_state(
    session_id: str, turn_id: str, vibe_home: str, *, boot_ns: int,
    shutdown_interrupted: bool = False, transcript_path: str = "", reopened_at_ns: int = 0,
    storage_root: str = "",
) -> tuple[str, int]:
    """Determine how to continue the exact turn in Vibe's saved projection.

    Thin wrapper delegating to _vibe_turn_recovery_state_impl.
    Parameters: session_id, turn_id, vibe_home, boot_ns, shutdown_interrupted, transcript_path, reopened_at_ns, storage_root.
    Returns: the _vibe_turn_recovery_state_impl result.
    """
    print(f"session_id={session_id}, turn_id={turn_id}, vibe_home={vibe_home}, boot_ns={boot_ns}, shutdown_interrupted={shutdown_interrupted}, transcript_path={transcript_path}, reopened_at_ns={reopened_at_ns}, storage_root={storage_root}", file=sys.stderr)
    _result = _vibe_turn_recovery_state_impl(session_id, turn_id, vibe_home, boot_ns=boot_ns, shutdown_interrupted=shutdown_interrupted, transcript_path=transcript_path, reopened_at_ns=reopened_at_ns, storage_root=storage_root)
    print(_result, file=sys.stderr)
    return _result

def _vibe_turn_recovery_state_impl(
    session_id: str, turn_id: str, vibe_home: str, *, boot_ns: int,
    shutdown_interrupted: bool = False, transcript_path: str = "", reopened_at_ns: int = 0,
    storage_root: str = "",
) -> tuple[str, int]:
    """Determine how to continue the exact turn in Vibe's saved projection.

    Parameters: session_id - exact native conversation; turn_id - last ACC turn;
        vibe_home - Vibe home used when no native directory was saved; boot_ns - current boot epoch
        in nanoseconds; shutdown_interrupted - ACC confirmed shutdown at the turn's end;
        transcript_path - exact native transcript directory reported by Vibe, if saved;
        reopened_at_ns - launch time when checking the outcome of Vibe's own recovery;
        storage_root - explicit Vibe save directory when no native path was reported.
    Returns: recovery state and native completion epoch in nanoseconds (zero if unavailable).
    """
    print(f"session_id={session_id} turn_id={turn_id} vibe_home={vibe_home} boot_ns={boot_ns} "
          f"shutdown_interrupted={shutdown_interrupted} transcript_path={transcript_path} "
          f"reopened_at_ns={reopened_at_ns} storage_root={storage_root}", file=sys.stderr)
    from agent_workflow_status import previous_shutdown_interrupted

    saved = vibe_projection_checkpoint(
        session_id, vibe_home, transcript_path=transcript_path, storage_root=storage_root,
    ) if turn_id else None
    if saved is None:
        print(("", 0), file=sys.stderr)
        return "", 0
    root, projection_path = saved
    try:
        checkpoint = json.loads(projection_path.read_text(encoding="utf-8"))
        projection = checkpoint["snapshot"]
        for record in _vibe_json_records(sorted((root / "journal").glob("*.jsonl")), tail_only=False):
            if record["sequence"] > checkpoint["snapshot_sequence"] and record["type"] == "projection_delta":
                for delta in record["payload"]["delta"]:
                    if isinstance(delta.get("state"), dict):
                        projection = delta["state"]
        turn = projection.get("latestTurn") or {}
        if (turn.get("id") != turn_id or turn.get("sessionId") != session_id
                or projection.get("activeCallbacks") or (projection.get("turnQueue") or {}).get("items")):
            print(("", 0), file=sys.stderr)
            return "", 0
        reason = turn.get("reason")
        status = turn.get("status")
        started_ms = turn.get("startedAt")
        started_before_boot = type(started_ms) is int and 0 < started_ms * 1_000_000 < boot_ns
        ended_ms = turn.get("completedAt")
        ended_ns = ended_ms * 1_000_000 if type(ended_ms) is int else 0
        interrupted = status == "interrupted"
        if reopened_at_ns:
            interrupted_on_reopen = (
                started_before_boot and ended_ns >= reopened_at_ns and interrupted
                and reason in {_VIBE_NO_REPLAY_WORK, _VIBE_RESTART_INTERRUPTION}
            )
            result = ("prompt", 0) if interrupted_on_reopen else ("", 0)
            print(result, file=sys.stderr)
            return result
        if status == "completed" and ended_ns > 0:
            result = ("complete", ended_ns)
            print(result, file=sys.stderr)
            return result
        if status == "in_progress" and started_before_boot and not ended_ns:
            print(("open", 0), file=sys.stderr)
            return "open", 0
        error = turn.get("error") or {}
        code = error.get("code")
        http_status = (error.get("details") or {}).get("httpStatus")
        if ended_ns >= boot_ns:
            print(("", 0), file=sys.stderr)
            return "", 0
        # The saved projection has the Harness error code before the app server
        # translates it for clients. A transport failure may have no HTTP response.
        shutdown_stream_failure = status == "failed" and (
            code in {"model_stream_incomplete", "incomplete_stream"}
            or (code == "model_stream_failed" and http_status is None)
        )
        interrupted_without_replay = interrupted and reason == _VIBE_NO_REPLAY_WORK
        shutdown_candidate = shutdown_stream_failure or (
            interrupted and reason not in _VIBE_INTENTIONAL_STOPS
        )
        if shutdown_candidate and not shutdown_interrupted and ended_ns > 0 and not interrupted_without_replay:
            shutdown_interrupted = previous_shutdown_interrupted(ended_ns, boot_ns)
        recoverable_end = interrupted_without_replay or (shutdown_candidate and shutdown_interrupted) or (
            status == "failed" and code == "model_stream_failed"
            and type(http_status) is int and (http_status == 408 or 500 <= http_status <= 599)
        )
        result = ("prompt", 0) if recoverable_end else ("", 0)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError):
        result = ("", 0)
    print(result, file=sys.stderr)
    return result


def _tail_text(path: Path, max_bytes: int = _TAIL_BYTES) -> str:
    """Return the trailing text of ``path`` bounded to ``max_bytes``."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > max_bytes:
                stream.seek(size - max_bytes)
                stream.readline()  # drop the partial first line
            data = stream.read(max_bytes)
    except OSError as exc:
        logger.warning("transcript tail read failed path=%s: %s", path, exc)
        return ""
    return data.decode("utf-8", errors="replace")


def _vibe_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield only executed Vibe tool-call inputs, excluding outputs and chat text.

    Journal action records wrap each executed call in ``payload.request.call``
    (``name`` plus structured ``arguments`` holding file paths and shell
    command text); chunk entries carry assistant ``tool_call`` content parts
    with the same ``arguments``. Tool results, hook payloads and plain
    assistant text are never scanned, mirroring the Grok input-only rule.

    Args:
        record: One Vibe journal record or chunk entry.

    Yields:
        Structured tool-call argument objects of executed tool actions.
    """
    payload = record.get("payload")
    if isinstance(payload, dict) and payload.get("kind") == "tool":
        request = payload.get("request")
        if isinstance(request, dict):
            call = request.get("call")
            if isinstance(call, dict):
                yield call
        return
    message = record.get("message")
    if not isinstance(message, dict):
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    for part in content:
        if isinstance(part, dict) and part.get("type") == "tool_call":
            arguments = part.get("arguments")
            if isinstance(arguments, dict):
                value = arguments.get("value")
                yield value if isinstance(value, dict) else arguments
