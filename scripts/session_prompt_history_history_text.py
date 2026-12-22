"""scripts/session_prompt_history.py — history_text slice.
"""
from __future__ import annotations


import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterable
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_json_records,
    _vibe_session_files,
)




_CLAUDE_GOAL_COMMAND = re.compile(
    r"<command-name>/goal</command-name>\s*<command-message>goal</command-message>"
    r"\s*<command-args>(.+)</command-args>", re.DOTALL,
)


def _user_prompt(record: dict[str, Any], kind: str) -> str:
    """Extract one real user turn, leaving assistant and tool records out.

    Parameters: record - native transcript item; kind - harness identifier.
    Returns: user text or an empty string for other records.
    """
    print(f"record=<private transcript item> kind={kind}", file=sys.stderr)
    result = ""
    if kind in CODEX_TRANSCRIPT_KINDS:
        payload = record.get("payload")
        if record.get("type") == "event_msg" and isinstance(payload, dict):
            if payload.get("type") == "user_message":
                result = _text_content(payload.get("message"))
    elif kind == "claude":
        message = record.get("message")
        if record.get("type") == "user" and isinstance(message, dict):
            if message.get("role") == "user" and not record.get("isMeta"):
                result = _text_content(message.get("content"))
                if record.get("rowSource") == "local":
                    if match := _CLAUDE_GOAL_COMMAND.fullmatch(result):
                        result = f"/goal {match[1]}"
                    elif result.startswith("<local-command-stdout>Goal set: ") and result.endswith("</local-command-stdout>"):
                        result = ""
    elif kind == "grok":
        if record.get("role") == "user":
            result = _text_content(record.get("content"))
        else:
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if isinstance(update, dict) and update.get("sessionUpdate") in {"user_message", "user_message_chunk"}:
                result = _text_content(update.get("content") or update.get("text"))
    print(f"result_length={len(result)}", file=sys.stderr)
    return result


def _transcript_files(entry: dict[str, Any]) -> list[Path]:
    """Locate only transcript files tied to the row's recorded runtime id.

    Parameters: entry - ACC registry row with kind, runtime id and launch env.
    Returns: provider transcript paths for that exact runtime id, possibly empty.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    result: list[Path] = []
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        print(result, file=sys.stderr)
        return result
    env = entry.get("launch_env") or {}
    if not isinstance(env, dict):
        env = {}
    if kind in CODEX_TRANSCRIPT_KINDS:
        home = str(env.get("CODEX_HOME") or Path.home() / ".codex")
        files = [
            path
            for path in _session_files(runtime_id, home)
            if path.stem.endswith(f"-{runtime_id}")
        ]
        result = list(reversed(files))
    elif kind == "claude":
        result = _claude_session_files(
            runtime_id,
            str(
                env.get("CLAUDE_CONFIG_DIR")
                or os.environ.get("CLAUDE_CONFIG_DIR")
                or ""
            ),
        )
    elif kind == "grok":
        result = _grok_session_files(
            runtime_id,
            str(env.get("GROK_HOME") or env.get("CODEX_HOME") or ""),
        )
    elif kind == "vibe":
        result = _vibe_session_files(
            runtime_id,
            str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or ""),
        )
    elif kind == "antigravity":
        result = antigravity_transcript_files(entry)
    print(result, file=sys.stderr)
    return result


def _cline_prompts(runtime_id: str, env: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Read Cline's per-session messages document with native image counts.

    Parameters: runtime_id - exact Cline session identifier; env - launch environment mapping.
    Returns: user message text and image-source pairs, excluding tool messages.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    home = Path(str(env.get("CLINE_HOME") or Path.home() / ".cline")).expanduser()
    path = home / "data" / "sessions" / runtime_id / f"{runtime_id}.messages.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("cline prompt history unavailable id=%s error=%s", runtime_id, exc)
        print([], file=sys.stderr)
        return []
    messages = data.get("messages") if isinstance(data, dict) else []
    result = [
        (text, content_image_sources(message.get("content")))
        for message in messages
        if isinstance(message, dict) and message.get("role") == "user"
        if (text := _text_content(message.get("content")))
    ] if isinstance(messages, list) else []
    print(f"prompts={len(result)}", file=sys.stderr)
    return result


def _records(files: Iterable[Path]) -> Iterable[dict[str, Any]]:
    """Stream complete JSONL files without retaining assistant text in memory."""
    for path in files:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict):
                        yield record
        except OSError as exc:
            logger.warning("prompt history transcript read failed path=%s error=%s", path, exc)


def _claude_records(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Read Claude records with human messages sent mid-turn as ordinary user records.

    Parameters: entry - registered Claude session.
    Returns: transcript records in order.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    result = []
    for record in _records(_transcript_files(entry)):
        queued = record.get("attachment")
        if record.get("type") == "attachment" and isinstance(queued, dict):
            origin = queued.get("origin")
            if (queued.get("type") == "queued_command" and queued.get("commandMode") == "prompt"
                    and isinstance(origin, dict) and origin.get("kind") == "human"):
                record = {"type": "user", "timestamp": record.get("timestamp"),
                          "message": {"role": "user", "content": queued.get("prompt")}}
        result.append(record)
    print(f"records={len(result)}", file=sys.stderr)
    return result
