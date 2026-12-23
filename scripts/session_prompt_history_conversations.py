"""scripts/session_prompt_history.py — conversations slice.
"""
from __future__ import annotations


import sys
from datetime import datetime, timezone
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
    turns = _provider_turns(kind, entry, include_metadata=include_metadata)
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



def _recorded_discussion(entry: dict[str, Any]) -> list[dict[str, str]]:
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
