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
    Parameters: entry, include_metadata.
    Returns: the _conversation_for_session_impl result.
    """
    print(f"entry={entry}, include_metadata={include_metadata}", file=sys.stderr)
    _result = _conversation_for_session_impl(entry, include_metadata=include_metadata)
    print(_result, file=sys.stderr)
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
    Returns: conversation turns with generated user-turn context removed.
    """
    print(f"entry={object.__repr__(entry)} include_metadata={include_metadata}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    records = list(_records(_transcript_files(entry))) if kind not in {"cline", "opencode", "vibe"} else []
    turns: list[dict[str, str]] = []
    if kind in CODEX_TRANSCRIPT_KINDS:
        turns = _codex_history_turns(records, include_metadata=include_metadata, include_agent=True)
    elif kind == "claude":
        seen_assistant_ids: set[str] = set()
        for record in records:
            role = record.get("type")
            if role == "user":
                text = _user_prompt(record, kind)
            elif role == "assistant":
                message = record.get("message")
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
            if text:
                turn = {"role": "agent" if role == "assistant" else "user", "text": text}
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
                        if text := _text_content(message.get("content")):
                            turn = {"role": "agent" if message["role"] == "assistant" else "user", "text": text}
                            if include_metadata and (stamp := _timestamp_text(message.get("timestamp") or message.get("createdAt") or message.get("ts"))):
                                turn["at"] = stamp
                            turns.append(turn)
            except (OSError, json.JSONDecodeError) as error:
                logger.debug("cline conversation unavailable id=%s error=%s", runtime_id, error)
    elif kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "")
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            turns = _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
    elif kind == "grok":
        chunk_role = ""
        chunk_index: object = None
        chunks: list[str] = []
        chunk_stamp = ""

        def flush_chunks() -> None:
            """Emit buffered Grok stream chunks as one conversation turn."""
            if chunks:
                if text := "".join(chunks).strip():
                    turn = {"role": chunk_role, "text": text}
                    if include_metadata and chunk_stamp:
                        turn["at"] = chunk_stamp
                    turns.append(turn)
                chunks.clear()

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
                    chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) if include_metadata else ""
                chunk_role, chunk_index = role, index
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    chunks.append(str(content.get("text") or ""))
                    if include_metadata:
                        chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) or chunk_stamp
                continue
            flush_chunks()
            chunk_role, chunk_index = "", None
            if update_type == "turn_completed" and turns and turns[-1]["role"] == "agent":
                if include_metadata:
                    turns[-1]["phase"] = "end_turn"
                continue
            if update_type in {"user_message", "agent_message"}:
                if text := _text_content(update.get("content") or update.get("text")):
                    turn = {"role": "user" if update_type == "user_message" else "agent", "text": text}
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
            # _text_content keeps only text parts, so assistant reasoning and
            # tool_call parts never enter the printed history.
            if text := _text_content(message.get("content")):
                turns.append({"role": "agent" if role == "assistant" else "user", "text": text})
    else:
        turns = [{"role": "user", "text": text} for text in prompts_for_session(entry)]

    visible_turns = []
    for turn in turns:
        if turn["role"] != "user":
            visible_turns.append(turn)
        elif text := _clean_history_prompt(turn["text"], kind):
            visible_turns.append({**turn, "text": text})
    turns = visible_turns
    initial = _clean_history_prompt(str(entry.get("copy_prompt") or ""), kind)
    first_user = next((turn for turn in turns if turn["role"] == "user"), None)
    if initial and (first_user is None or first_user["text"] != initial):
        turns.insert(0, {"role": "user", "text": initial})
    logger.info("conversation read session=%s kind=%s turns=%d", entry.get("id") or "(unknown)", kind, len(turns))
    print(f"turns={len(turns)}", file=sys.stderr)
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
                               **model_metadata, **({"at": stamp} if stamp else {})})
            user_at = stamp
        elif discussion:
            agent_messages.append(turn)
    flush_agent_messages(next_user=False)
    logger.info("discussion grouped session=%s rows=%d", entry.get("id") or "(unknown)", len(discussion))
    return discussion
