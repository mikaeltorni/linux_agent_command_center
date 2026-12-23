"""scripts/session_prompt_history.py — read each provider's transcript as conversation turns."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _claude_turns(entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Read Claude messages, once per assistant message ID.

    Parameters: entry - exact registered session; include_metadata - retain per-turn details.
    Returns: turns with raw text and an "_images" list for user images.
    """
    turns: list[dict[str, Any]] = []
    seen_assistant_ids: set[str] = set()
    records = _claude_records(entry)
    for record in records:
        role = record.get("type")
        message = record.get("message")
        images = []
        if role == "user":
            text = _user_prompt(record, "claude")
            if isinstance(message, dict):
                images = content_image_sources(message.get("content"))
        elif role == "assistant":
            text = _text_content(message.get("content")) if isinstance(message, dict) else ""
            if not text:
                continue
            identifier = str(message.get("id") or "") if isinstance(message, dict) else ""
            if identifier and identifier in seen_assistant_ids:
                continue
            if identifier:
                seen_assistant_ids.add(identifier)
        else:
            continue
        if text or images:
            turn = {"role": "agent" if role == "assistant" else "user", "text": text}
            if role == "user" and images:
                turn["_images"] = images
            if include_metadata and role == "assistant" and isinstance(message, dict):
                if stop_reason := message.get("stop_reason"):
                    turn["phase"] = str(stop_reason)
            if include_metadata and (stamp := _timestamp_text(record.get("timestamp"))):
                turn["at"] = stamp
            turns.append(turn)
    return turns


def _cline_turns(entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Read the message file Cline keeps for one session.

    Parameters: entry - exact registered session; include_metadata - retain per-turn details.
    Returns: turns with raw text and an "_images" list for user images.
    """
    turns: list[dict[str, Any]] = []
    runtime_id = str(entry.get("runtime_session_id") or "")
    env = entry.get("launch_env") or {}
    if runtime_id and isinstance(env, dict):
        home = Path(str(env.get("CLINE_HOME") or Path.home() / ".cline")).expanduser()
        path = home / "data" / "sessions" / runtime_id / f"{runtime_id}.messages.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            messages = data.get("messages", []) if isinstance(data, dict) else []
            for message in messages if isinstance(messages, list) else []:
                if isinstance(message, dict) and message.get("role") in {"user", "assistant"}:
                    content = message.get("content")
                    if text := _text_content(content):
                        turn = {"role": "agent" if message["role"] == "assistant" else "user", "text": text}
                        if message["role"] == "user" and (images := content_image_sources(content)):
                            turn["_images"] = images
                        if include_metadata and (stamp := _timestamp_text(message.get("timestamp") or message.get("createdAt") or message.get("ts"))):
                            turn["at"] = stamp
                        turns.append(turn)
        except (OSError, json.JSONDecodeError) as error:
            logger.debug("cline conversation unavailable id=%s error=%s", runtime_id, error)
    return turns


def _grok_turns(entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Join Grok stream chunks into whole turns.

    Parameters: entry - exact registered session; include_metadata - retain per-turn details.
    Returns: turns with raw text and an "_images" list for user images.
    """
    turns: list[dict[str, Any]] = []
    chunk_role = ""
    chunk_index: object = None
    chunks: list[str] = []
    chunk_images: list[str] = []
    chunk_stamp = ""

    def flush_chunks() -> None:
        """Emit buffered Grok stream chunks as one conversation turn."""
        print(f"chunks={len(chunks)} role={chunk_role} images={len(chunk_images)}", file=sys.stderr)
        if chunks or chunk_images:
            text = "".join(chunks).strip()
            if text or chunk_images:
                turn: dict[str, Any] = {"role": chunk_role, "text": text}
                if chunk_role == "user" and chunk_images:
                    turn["_images"] = chunk_images
                if include_metadata and chunk_stamp:
                    turn["at"] = chunk_stamp
                turns.append(turn)
            chunks.clear()
        print(None, file=sys.stderr)

    for record in _records(_transcript_files(entry)):
        params = record.get("params")
        update = params.get("update") if isinstance(params, dict) else None
        if not isinstance(update, dict):
            continue
        update_type = update.get("sessionUpdate")
        if update_type in {"user_message_chunk", "agent_message_chunk"}:
            role = "user" if update_type == "user_message_chunk" else "agent"
            index = (update.get("_meta") or {}).get("promptIndex")
            if role != chunk_role or index != chunk_index:
                flush_chunks()
                chunk_images = []
                chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) if include_metadata else ""
            chunk_role, chunk_index = role, index
            text, images = grok_stream_content(update.get("content") or update.get("text"))
            if text:
                chunks.append(text)
            chunk_images += images
            if include_metadata and text:
                chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) or chunk_stamp
            continue
        flush_chunks()
        chunk_role, chunk_index = "", None
        chunk_images = []
        if update_type == "turn_completed" and turns and turns[-1]["role"] == "agent":
            if include_metadata:
                turns[-1]["phase"] = "end_turn"
            continue
        if update_type in {"user_message", "agent_message"}:
            text, images = grok_content(update.get("content") or update.get("text"))
            if text or images:
                turn = {"role": "user" if update_type == "user_message" else "agent", "text": text}
                if update_type == "user_message" and images:
                    turn["_images"] = images
                if include_metadata and (stamp := _timestamp_text(record.get("timestamp") or record.get("time"))):
                    turn["at"] = stamp
                turns.append(turn)
    flush_chunks()
    return turns


def _vibe_turns(entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Read Vibe chat messages without injected input.

    Parameters: entry - exact registered session; include_metadata - accepted for a uniform reader call.
    Returns: turns with raw text and an "_images" list for user images.
    """
    turns: list[dict[str, Any]] = []
    for record in _vibe_chat_records(entry):
        message = record["message"]
        role = message.get("role")
        if role == "user" and record.get("source") == "injection":
            continue
        content = message.get("content")
        # _text_content keeps only text parts, so assistant reasoning and
        # tool_call parts never enter the printed history.
        text = _text_content(content)
        images = content_image_sources(content) if role == "user" else []
        if text or images:
            turn = {"role": "agent" if role == "assistant" else "user", "text": text}
            if images:
                turn["_images"] = images
            turns.append(turn)
    return turns


def _provider_turns(kind: str, entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Read one session's turns in its provider's format.

    Parameters: kind - session kind; entry - exact registered session; include_metadata - retain per-turn details.
    Returns: turns in order; the recorded prompts when the provider keeps no readable transcript.
    """
    if kind in CODEX_TRANSCRIPT_KINDS:
        return _codex_history_turns(
            list(_records(_transcript_files(entry))), include_metadata=include_metadata, include_agent=True,
        )
    if kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "").strip() or assigned_runtime_session_id(entry)
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            return _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
        return []
    reader = {
        "claude": _claude_turns, "cline": _cline_turns, "grok": _grok_turns, "vibe": _vibe_turns,
    }.get(kind)
    if reader is not None:
        return reader(entry, include_metadata=include_metadata)
    turns = antigravity_turns(entry) if kind == "antigravity" else []
    return turns or [{"role": "user", "text": text, "_images": images}
                     for text, images in _recorded_prompts(entry)]
