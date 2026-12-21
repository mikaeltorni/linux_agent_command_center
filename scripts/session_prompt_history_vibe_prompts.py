"""scripts/session_prompt_history.py — vibe_prompts slice.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_json_records,
    _vibe_session_files,
)




def _vibe_client_id(message: dict[str, Any]) -> str:
    """Identify a submitted Vibe message across replayed chunks.

    Parameters: message - native user message.
    Returns: the first client message ID or an empty string when unavailable.
    """
    print("message=<private user message>", file=sys.stderr)
    content = message.get("content")
    for part in content if isinstance(content, list) else ():
        meta = part.get("_meta") if isinstance(part, dict) else None
        client_id = meta.get("vibe_client_message_id") if isinstance(meta, dict) else None
        if isinstance(client_id, str) and client_id:
            print(client_id, file=sys.stderr)
            return client_id
    print("", file=sys.stderr)
    return ""


def _vibe_chat_records(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Read Vibe's user and assistant chunk records in native turn order.

    Parameters: entry - ACC registry row for one Vibe session.
    Returns: chat records in native turn order with replayed submissions removed.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    records = []
    seen = set()
    launch = _clean_history_prompt(str(entry.get("copy_prompt") or ""), "vibe")
    for record in _vibe_json_records(_transcript_files(entry), tail_only=False):
        message = record.get("message")
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
            continue
        if message["role"] == "user" and record.get("source") != "injection":
            if client_id := _vibe_client_id(message):
                if client_id in seen:
                    continue
                seen.add(client_id)
            # Chunk order can put a steering message before the launch in turn zero.
            if launch and record.get("turn_index") == 0:
                if _clean_history_prompt(_text_content(message.get("content")), "vibe") == launch:
                    records.insert(0, record)
                    launch = ""
                    continue
        records.append(record)
    if all(type(record.get("turn_index")) is int for record in records):
        records.sort(key=lambda record: record["turn_index"])
    print(f"records={len(records)}", file=sys.stderr)
    return records


def _codex_work_intervals(entry: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    """Pair native turn lifecycle events, excluding unconfirmed or malformed runs."""
    intervals: list[tuple[datetime, datetime]] = []
    started: datetime | None = None
    for record in _records(_transcript_files(entry)):
        if record.get("type") != "event_msg":
            continue
        payload = record.get("payload")
        event = payload.get("type") if isinstance(payload, dict) else None
        if event not in {"task_started", "task_complete"}:
            continue
        stamp = _timestamp_text(record.get("timestamp"))
        if not stamp:
            continue
        at = datetime.fromisoformat(stamp)
        if event == "task_started":
            started = at
        elif started is not None:
            if at >= started:
                intervals.append((started, at))
            started = None
    logger.debug("completed work intervals session=%s count=%d", entry.get("id") or "(unknown)", len(intervals))
    return intervals


def prompts_for_session(entry: dict[str, Any]) -> list[str]:
    """Return all available human prompts for one ACC registry row, oldest first.

    Parameters: entry - registered session identifying the provider and transcript.
    Returns: chronological human prompts with generated launch context removed.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    initial = _clean_history_prompt(str(entry.get("copy_prompt") or ""), kind)
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    env = entry.get("launch_env") or {}
    if not isinstance(env, dict):
        env = {}
    valid_runtime_id = bool(runtime_id) and all(
        char.isalnum() or char in "-_" for char in runtime_id
    )
    if valid_runtime_id and kind == "cline":
        prompts = _cline_prompts(runtime_id, env)
    elif valid_runtime_id and kind == "opencode":
        prompts = _opencode_prompts(runtime_id, env)
    elif kind in CODEX_TRANSCRIPT_KINDS:
        prompts = [
            turn["text"]
            for turn in _codex_history_turns(_records(_transcript_files(entry)),
                                             include_metadata=False, include_agent=False)
        ]
    elif kind == "grok":
        prompts = []
        chunk_index: object = None
        chunks: list[str] = []
        for record in _records(_transcript_files(entry)):
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if not isinstance(update, dict):
                update = {}
            if update.get("sessionUpdate") == "user_message_chunk":
                index = (update.get("_meta") or {}).get("promptIndex")
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    text = str(content.get("text") or "")
                else:
                    text = _user_prompt(record, kind)
                if index != chunk_index and chunks:
                    prompts.append("".join(chunks).strip())
                    chunks = []
                chunk_index = index
                if text:
                    chunks.append(text)
                continue
            if chunks:
                prompts.append("".join(chunks).strip())
                chunks = []
                chunk_index = None
            if text := _user_prompt(record, kind):
                prompts.append(text)
        if chunks:
            prompts.append("".join(chunks).strip())
    elif kind == "vibe":
        prompts = []
        for record in _vibe_chat_records(entry):
            message = record["message"]
            if message.get("role") == "user" and record.get("source") != "injection":
                if text := _text_content(message.get("content")):
                    prompts.append(text)
    else:
        prompts = [
            prompt
            for record in _records(_transcript_files(entry))
            if (prompt := _user_prompt(record, kind))
        ]
    prompts = [text for prompt in prompts if (text := _clean_history_prompt(prompt, kind))]
    if initial and (not prompts or prompts[0] != initial):
        prompts.insert(0, initial)
    logger.info(
        "prompt history read session=%s kind=%s prompts=%s",
        entry.get("id") or "(unknown)", kind, len(prompts),
    )
    print(f"prompts={len(prompts)}", file=sys.stderr)
    return prompts
