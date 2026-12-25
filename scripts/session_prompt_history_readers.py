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
            text = _claude_user_text(record)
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
            _transcript_files(entry), include_metadata=include_metadata, include_agent=True,
        )
    if kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "").strip() or assigned_runtime_session_id(entry)
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            return _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
        return []
    reader = {
        "claude": _claude_turns, "vibe": _vibe_turns,
    }.get(kind)
    if reader is not None:
        return reader(entry, include_metadata=include_metadata)
    turns = [
        turn if include_metadata else {key: value for key, value in turn.items() if key not in {"at", "phase"}}
        for turn in _harness_turns(kind, entry)
    ]
    if kind in {"cline", "grok"}:
        return turns
    return turns or [{"role": "user", "text": text, "_images": images}
                     for text, images in _recorded_prompts(entry)]
