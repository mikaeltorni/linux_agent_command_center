"""scripts/session_prompt_history.py — conversations slice.
"""
from __future__ import annotations


import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable




def conversation_for_session(
    entry: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Return ordered, human-readable user and agent turns for one runtime id.

    Thin wrapper delegating to _conversation_for_session_impl.
    Parameters: entry - exact registered session; include_metadata - retain turn details.
    Returns: the _conversation_for_session_impl result.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')} include_metadata={include_metadata}", file=sys.stderr)
    _result = _conversation_for_session_impl(entry, include_metadata=include_metadata)
    print(f"turns=<redacted count={len(_result)}>", file=sys.stderr)
    return _result

def _conversation_for_session_impl(
    entry: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Return ordered, human-readable user and agent turns for one runtime id.

    Prompt extraction remains the compatibility path for providers without a
    transcript. Codex goal objectives with explicit user provenance are shown as
    /goal prompts. Tool calls, tool results, and injected context are omitted.
    Parameters: entry - exact registered session; include_metadata - retain per-turn
        timestamps, phases, model ids and reasoning effort when recorded.
    Returns: conversation turns with generated user-turn context removed and image markers shown.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')} include_metadata={include_metadata}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    records = list(_records(_transcript_files(entry))) if kind not in {"claude", "cline", "opencode", "vibe", "antigravity"} else []
    turns: list[dict[str, Any]] = []
    if kind in CODEX_TRANSCRIPT_KINDS:
        turns = _codex_history_turns(records, include_metadata=include_metadata, include_agent=True)
    elif kind == "claude":
        seen_assistant_ids: set[str] = set()
        records = _claude_records(entry)
        for record in records:
            role = record.get("type")
            message = record.get("message")
            images = []
            if role == "user":
                text = _user_prompt(record, kind)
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
    elif kind == "cline":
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
    elif kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "").strip() or assigned_runtime_session_id(entry)
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            turns = _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
    elif kind == "grok":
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

        for record in records:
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
    elif kind == "vibe":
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
    elif kind == "antigravity":
        turns = antigravity_turns(entry)
        if not turns:
            turns = [{"role": "user", "text": text, "_images": images}
                 for text, images in prompt_records_for_session(entry)]
    else:
        turns = [{"role": "user", "text": text, "_images": images}
                 for text, images in prompt_records_for_session(entry)]

    visible_turns = []
    for turn in turns:
        visible = {key: value for key, value in turn.items() if key != "_images"}
        if turn["role"] == "user":
            text, sources = _visible_prompt(turn["text"], kind, turn.get("_images") or [])
            if not text:
                continue
            visible["text"] = text
            if sources:
                visible["image_sources"] = sources
        visible_turns.append(visible)
    turns = visible_turns
    launch_text, launch_images = _launch_prompt(entry)
    first_user = next((turn for turn in turns if turn["role"] == "user"), None)
    if launch_text and (first_user is None or history_prompt_identity(first_user["text"]) != history_prompt_identity(launch_text)):
        turns.insert(0, {"role": "user", "text": launch_text,
                         **({"image_sources": launch_images} if launch_images else {})})
    elif launch_text and launch_images and not first_user.get("image_sources"):
        first_user["image_sources"] = launch_images
    logger.info("conversation read session=%s kind=%s turns=%d", entry.get("id") or "(unknown)", kind, len(turns))
    print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
    return turns



def discussion_for_session(entry: dict[str, Any]) -> list[dict[str, str]]:
    """Keep completed replies, turn times, model settings, and confirmed work.

    Model and effort values follow each recorded Codex-family turn context.
    """
    discussion: list[dict[str, str]] = []
    agent_messages: list[dict[str, str]] = []
    kind = str(entry.get("kind") or "")
    intervals = _codex_work_intervals(entry) if kind in CODEX_TRANSCRIPT_KINDS else []
    user_at = ""

    def work_summary(final_at: str, count: int) -> str:
        """Describe observed agent activity without inventing a missing duration."""
        count_text = f"{count} message{'s' if count != 1 else ''}"
        if user_at and final_at and intervals:
            started = datetime.fromisoformat(user_at)
            finished = datetime.fromisoformat(final_at)
            if finished >= started:
                seconds = sum(
                    (min(finished, end) - max(started, start)).total_seconds()
                    for start, end in intervals
                    if min(finished, end) > max(started, start)
                )
                if seconds > 0:
                    minutes = max(1, round(seconds / 60))
                    hours, remainder = divmod(minutes, 60)
                    duration = (
                        f"{hours}h {remainder} minute{'s' if remainder != 1 else ''}"
                        if hours and remainder else f"{hours}h" if hours
                        else f"{minutes} minute{'s' if minutes != 1 else ''}"
                    )
                    return f"Agent finished in {duration} with {count_text}"
        return f"Agent finished after {count_text}"

    def flush_agent_messages(*, next_user: bool) -> None:
        """Move a completed agent-message batch into the rendered discussion."""
        if agent_messages:
            final = agent_messages[-1]
            completed = (
                next_user or kind not in {"codex", "claude", "grok"}
                or final.get("phase") in {"final_answer", "end_turn"}
            )
            if completed:
                stamp = final.get("at", "")
                model_metadata = {
                    key: final[key] for key in ("model", "effort") if final.get(key)
                }
                discussion.append({"role": "work", "text": work_summary(stamp, len(agent_messages)),
                                   **model_metadata,
                                   **({"at": stamp} if stamp else {})})
                discussion.append({"role": "agent", "text": final["text"],
                                   **model_metadata, **({"at": stamp} if stamp else {})})
            agent_messages.clear()

    for turn in conversation_for_session(entry, include_metadata=True):
        if turn["role"] == "user":
            flush_agent_messages(next_user=True)
            stamp = turn.get("at", "")
            if not discussion and not stamp:
                stamp = _timestamp_text(entry.get("created_at"))
            model_metadata = {
                key: turn[key] for key in ("model", "effort") if turn.get(key)
            }
            discussion.append({"role": "user", "text": turn["text"],
                               **({"image_sources": turn["image_sources"]} if turn.get("image_sources") else {}),
                               **model_metadata, **({"at": stamp} if stamp else {})})
            user_at = stamp
        elif discussion:
            agent_messages.append(turn)
    flush_agent_messages(next_user=False)
    logger.info("discussion grouped session=%s rows=%d", entry.get("id") or "(unknown)", len(discussion))
    return discussion
