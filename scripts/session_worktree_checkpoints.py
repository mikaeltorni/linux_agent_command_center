"""scripts/session_worktree.py — checkpoints slice.
"""
from __future__ import annotations


import json
import re
import sys
from datetime import datetime
from pathlib import Path




def _session_files(session_id: str, codex_home: str) -> list[Path]:
    """Return rollout files for one session, reusing recently found paths.

    Parameters: session_id - native conversation ID; codex_home - saved account home.
    Returns: rollout paths, newest modification first; empty without a match.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    result: list[Path] = []
    if not session_id or not codex_home:
        print(result, file=sys.stderr)
        return result
    root = Path(codex_home).expanduser() / "sessions"
    key = (session_id, str(root))
    now = time.monotonic()
    found_at, files = _ROLLOUT_PATHS.get(key, (0.0, []))
    if files and now - found_at < _ROLLOUT_PATHS_TTL_SECONDS:
        try:
            result = sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)
            print(result, file=sys.stderr)
            return result
        except OSError as exc:
            logger.debug("cached rollout vanished id=%s: %s", session_id, exc)
    _ROLLOUT_PATHS.pop(key, None)
    if not root.is_dir():
        print(result, file=sys.stderr)
        return result
    try:
        files = list(root.rglob(f"*{session_id}.jsonl"))
        result = sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError as exc:
        logger.warning("session rollout scan failed id=%s: %s", session_id, exc)
    if result:
        _ROLLOUT_PATHS[key] = (now, result)
    print(result, file=sys.stderr)
    return result


def latest_codex_effort_checkpoint(session_id: str, codex_home: str) -> tuple[float, str] | None:
    """Read the latest native settings checkpoint owned by this conversation.

    Parameters: session_id - exact conversation ID; codex_home - saved account home.
    Returns: checkpoint epoch and observed effort label, or None without a match.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    from agent_model_catalog import CODEX_STATUS_EFFORTS

    result = None
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", session_id):
        print(result, file=sys.stderr)
        return result
    paths = _session_files(session_id, codex_home)
    if len(paths) != 1:
        print(result, file=sys.stderr)
        return result
    try:
        with paths[0].open("rb") as stream:
            meta = json.loads(stream.readline())
            if meta.get("type") == "session_meta" and meta.get("payload", {}).get("id") == session_id:
                for line in stream:
                    if b'"thread_settings_applied"' not in line:
                        continue
                    try:
                        item = json.loads(line)
                        payload = item.get("payload") or {}
                        if (item.get("type") != "event_msg" or payload.get("type") != "thread_settings_applied"
                                or payload.get("thread_id") != session_id):
                            continue
                        effort = payload["thread_settings"]["reasoning_effort"]
                        if effort is None or effort == "none":
                            effort = "default"
                        timestamp = datetime.fromisoformat(item["timestamp"])
                        if effort in CODEX_STATUS_EFFORTS and timestamp.tzinfo is not None:
                            result = (timestamp.timestamp(), effort)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        continue
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    print(result, file=sys.stderr)
    return result


def latest_provider_rollout_turn(session_id: str, codex_home: str) -> tuple[str, float, str, int] | None:
    """Read the latest native turn boundary for a registered provider rollout.

    Parameters: session_id - exact conversation ID; codex_home - saved provider home.
    Returns: turn ID, start epoch in seconds, final event and end epoch in nanoseconds
        (zero while open), or None without a unique rollout.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    paths = _session_files(session_id, codex_home) if re.fullmatch(
        r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", session_id
    ) else []
    result = read_provider_rollout_turn(paths[0], session_id) if len(paths) == 1 else None
    print(result, file=sys.stderr)
    return result


def read_provider_rollout_turn(path: Path, session_id: str) -> tuple[str, float, str, int] | None:
    """Read the latest native turn from a specific rollout with matching metadata.

    Parameters: path - exact native rollout path; session_id - expected conversation ID.
    Returns: turn ID, start epoch, final event and end epoch in nanoseconds, or None.
    """
    print(f"path={path} session_id={session_id}", file=sys.stderr)
    from agent_workflow_status import parse_native_workflow_event

    result = None
    try:
        with path.open(encoding="utf-8") as stream:
            meta = json.loads(stream.readline())
            if meta.get("type") != "session_meta" or (meta.get("payload") or {}).get("id") != session_id:
                print(result, file=sys.stderr)
                return result
            for line in stream:
                if not any(marker in line for marker in ('"task_started"', '"task_complete"', '"turn_aborted"', '"thread_rolled_back"')):
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict) or item.get("type") != "event_msg":
                    continue
                payload = item.get("payload")
                if not isinstance(payload, dict):
                    continue
                if payload.get("type") == "thread_rolled_back":
                    result = None
                    continue
                if result and payload.get("type") in {"task_complete", "turn_aborted"} and not payload.get("turn_id"):
                    item["payload"] = {**payload, "turn_id": result[0]}
                event = parse_native_workflow_event(item)
                if event is None:
                    continue
                selector, turn_id, timestamp, _continued = event
                if selector == "task_started":
                    result = (turn_id, timestamp, selector, 0)
                elif result and result[0] == turn_id:
                    result = (turn_id, result[1], selector, int(timestamp * 1_000_000_000))
    except (OSError, ValueError, AttributeError):
        result = None
    print(result, file=sys.stderr)
    return result
