"""scripts/session_prompt_history.py — vibe_prompts slice.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from session_prompt_cache import appended_items, unchanged_items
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
    launch = history_prompt_identity(_clean_history_prompt(str(entry.get("copy_prompt") or ""), "vibe"))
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
                if history_prompt_identity(_clean_history_prompt(_text_content(message.get("content")), "vibe")) == launch:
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


def _visible_prompt(text: str, kind: str, images: list[str]) -> tuple[str, list[str]]:
    """Clean one raw prompt while keeping its attachments.

    Parameters: text - raw prompt; kind - harness identifier; images - native attachment sources.
    Returns: display text with image markers, and sources available for viewing.
    """
    print(f"text=<redacted length={len(text)}> kind={kind} images={len(images)}", file=sys.stderr)
    # OpenCode text already numbers its images among all attached files.
    count = 0 if kind == "opencode" else len(images)
    result = (_clean_history_prompt(text, kind, native_images=count), prompt_image_sources(text, images))
    print(f"text=<redacted length={len(result[0])}> sources={len(result[1])}", file=sys.stderr)
    return result


def _launch_prompt(entry: dict[str, Any]) -> tuple[str, list[str]]:
    """Read the prompt and images saved when ACC launched the session.

    Parameters: entry - registered session row.
    Returns: display text and launch image sources, both empty without a saved prompt.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    raw = str(entry.get("copy_prompt") or "")
    result = _visible_prompt(raw, str(entry.get("kind") or ""), launch_image_sources(entry)) if raw else ("", [])
    print(f"text=<redacted length={len(result[0])}> sources={len(result[1])}", file=sys.stderr)
    return result


def _claude_prompt(record: dict[str, Any]) -> tuple[str, list[str]] | None:
    """Read the prompt in one Claude record.

    Parameters: record - transcript record.
    Returns: display text and image sources, or None for other records.
    """
    print("record=<private transcript item>", file=sys.stderr)
    record = _claude_user_record(record)
    message = record.get("message")
    result = None
    if (record.get("type") == "user" and not record.get("isMeta")
            and isinstance(message, dict) and message.get("role") == "user"):
        text = _user_prompt(record, "claude")
        images = content_image_sources(message.get("content"))
        if text or images:
            result = text, images
    print(f"found={result is not None}", file=sys.stderr)
    return result


def _recorded_prompts(entry: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Return the prompts one session recorded itself, with attachments, oldest first.

    Parameters: entry - registered session identifying the provider and transcript.
    Returns: display text and image sources for each prompt.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    if not runtime_id and kind in {"opencode", "claude"}:
        runtime_id = assigned_runtime_session_id(entry)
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
    elif kind == "claude":
        prompts = []
        for path in _transcript_files(entry):
            try:
                prompts += appended_items(path, "claude", _claude_prompt)
            except OSError as exc:
                logger.warning("prompt history transcript read failed path=%s error=%s", path, exc)
    elif kind in CODEX_TRANSCRIPT_KINDS:
        prompts = unchanged_items("codex", _transcript_files(entry), lambda files: [
            (turn["text"], turn.get("_images") or [])
            for turn in _codex_history_turns(_records(files), include_metadata=False, include_agent=False)
        ])
    elif kind == "grok":
        prompts = []
        chunk_index: object = None
        chunks: list[str] = []
        chunk_images = []
        for record in _records(_transcript_files(entry)):
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if not isinstance(update, dict):
                update = {}
            event = update.get("sessionUpdate")
            if event == "user_message_chunk":
                index = (update.get("_meta") or {}).get("promptIndex")
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    text, images = grok_stream_content(content)
                else:
                    text = _user_prompt(record, kind)
                    images = content_image_sources(content)
                if index != chunk_index and (chunks or chunk_images):
                    prompts.append(("".join(chunks).strip(), chunk_images))
                    chunks = []
                    chunk_images = []
                chunk_index = index
                if text:
                    chunks.append(text)
                chunk_images += images
                continue
            if chunks or chunk_images:
                prompts.append(("".join(chunks).strip(), chunk_images))
                chunks = []
                chunk_images = []
                chunk_index = None
            if event == "user_message":
                text, images = grok_content(update.get("content") or update.get("text"))
            elif record.get("role") == "user":
                text, images = grok_content(record.get("content"))
            else:
                text, images = "", []
            if text or images:
                prompts.append((text, images))
        if chunks or chunk_images:
            prompts.append(("".join(chunks).strip(), chunk_images))
    elif kind == "vibe":
        prompts = []
        for record in _vibe_chat_records(entry):
            message = record["message"]
            if message.get("role") == "user" and record.get("source") != "injection":
                content = message.get("content")
                text = _text_content(content)
                images = content_image_sources(content)
                if text or images:
                    prompts.append((text, images))
    elif kind == "antigravity":
        prompts = antigravity_prompts(entry)
        if not prompts:
            launch_images = antigravity_launch_images(entry)
            if launch_images:
                prompts = [(str(entry.get("copy_prompt") or ""), launch_images)]
    else:
        prompts = [
            (prompt, [])
            for record in _records(_transcript_files(entry))
            if (prompt := _user_prompt(record, kind))
        ]
    prompts = [
        record for prompt, images in prompts
        if (record := _visible_prompt(prompt, kind, images))[0]
    ]
    initial, launch_images = _launch_prompt(entry)
    if initial and (not prompts or history_prompt_identity(prompts[0][0]) != history_prompt_identity(initial)):
        prompts.insert(0, (initial, launch_images))
    elif initial and launch_images and not prompts[0][1]:
        prompts[0] = (prompts[0][0], launch_images)
    logger.info(
        "prompt history read session=%s kind=%s prompts=%s",
        entry.get("id") or "(unknown)", kind, len(prompts),
    )
    print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
    return prompts
