"""scripts/session_prompt_history.py — vibe_goal slice.
"""
from __future__ import annotations

import sys
from typing import Any, Callable, Iterable
from agent_model_catalog import strip_free_marker




def vibe_goal_for_session(entry: dict[str, Any]) -> str:
    """Return the active goal objective of a Vibe session launched in goal mode.

    Parameters: entry - ACC registry row for one session.
    Returns: the objective after the ``Goal:`` prefix of the latest prompt, or an empty string when the session is not a goal-driven Vibe session.
    """
    print(f"entry={entry}")
    result = ""
    if str(entry.get("kind") or "").strip().lower() == "vibe":
        is_goal, text, _ = vibe_prompt_context(entry)
        if is_goal:
            result = text
    print(result)
    return result


def _codex_history_turns(
    records: Iterable[dict[str, Any]], *, include_metadata: bool, include_agent: bool,
) -> list[dict[str, Any]]:
    """Select user and assistant history from the Codex transcript in record order.

    Thin wrapper delegating to __codex_history_turns_impl.
    Parameters: records - rollout items; include_metadata - keep turn details;
        include_agent - keep replies.
    Returns: turns with optional metadata; user turns retain internal native image sources.
    """
    print(f"records=<redacted> include_metadata={include_metadata} include_agent={include_agent}", file=sys.stderr)
    _result = __codex_history_turns_impl(records, include_metadata=include_metadata, include_agent=include_agent)
    print(f"turns={len(_result)}", file=sys.stderr)
    return _result

def _codex_embedded_images(index: int, text: str, inputs: list[tuple]) -> list[str]:
    """Find the embedded pictures recorded for one Codex input event.

    Parameters: index - event position; text - event prompt; inputs - collected model-input rows.
    Returns: sources from the nearest input with the same prompt, or empty.
    """
    print(f"index={index} text_length={len(text)} inputs={len(inputs)}", file=sys.stderr)
    matches = [row for row in inputs if row[2] and row[1].strip() == text.strip()]
    result = min(matches, key=lambda row: abs(row[0] - index))[2] if matches else []
    print(f"images={len(result)}", file=sys.stderr)
    return result


def __codex_history_turns_impl(
    records: Iterable[dict[str, Any]], *, include_metadata: bool, include_agent: bool,
) -> list[dict[str, Any]]:
    """Select user and assistant history from the Codex transcript in record order.

    Parameters: records - parsed rollout records; include_metadata - attach turn
        timestamps, model and effort; include_agent - include assistant replies.
    Returns: ordered history turns before launch-prompt fallback and display cleaning;
        user turns retain internal native image sources.
    """
    print(f"records=<redacted> include_metadata={include_metadata} include_agent={include_agent}",
          file=sys.stderr)
    turns: list[dict[str, Any]] = []
    typed_users: list[tuple[int, str, list[str], str, str, str]] = []
    event_users: list[tuple[int, str, list[str], str, str, str]] = []
    plain_users: list[tuple[int, str, list[str], str, str, str]] = []
    goals: list[tuple[int, str, list[str], str, str, str]] = []
    agents: list[tuple[int, str, str, str, str, str]] = []
    current_model = ""
    current_effort = ""
    for index, record in enumerate(records):
        payload = record.get("payload")
        if record.get("type") == "turn_context":
            if include_metadata and isinstance(payload, dict):
                if "model" in payload:
                    current_model = strip_free_marker(_metadata_text(payload.get("model")))
                if "effort" in payload:
                    current_effort = _metadata_text(payload.get("effort"))
            continue
        if not isinstance(payload, dict):
            continue
        stamp = _timestamp_text(record.get("timestamp")) if include_metadata else ""
        if record.get("type") == "event_msg" and payload.get("type") == "user_message":
            if text := _text_content(payload.get("message")):
                if not _is_codex_internal_content(text):
                    images = codex_event_image_sources(payload)
                    event_users.append((index, text, images, stamp, current_model, current_effort))
        if record.get("type") != "response_item" or payload.get("type") != "message":
            continue
        role = payload.get("role")
        if role == "assistant" and include_agent:
            if text := _text_content(payload.get("content")):
                agents.append((
                    index, text, str(payload.get("phase") or ""), stamp,
                    current_model, current_effort,
                ))
        if role != "user":
            continue
        content = payload.get("content")
        text = _codex_user_text(content)
        images = codex_content_image_sources(content)
        metadata = payload.get("internal_chat_message_metadata_passthrough")
        kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
        if kinds == ["user.goal"]:
            if prompt := _codex_goal_prompt(text):
                goals.append((index, prompt, images or _codex_goal_images(text), stamp, current_model, current_effort))
        elif text and not _is_codex_internal_content(text):
            if isinstance(kinds, list):
                if any(isinstance(item, str) and item.startswith("user.")
                       and item not in {"user.goal", "user.goal.omitted"} for item in kinds):
                    typed_users.append((index, text, images, stamp, current_model, current_effort))
            else:
                plain_users.append((index, text, images, stamp, current_model, current_effort))
    # Event attachments are often deleted clipboard files; the matching model
    # input keeps the picture itself.
    event_users = [
        (index, text, _codex_embedded_images(index, text, plain_users) or images, *rest) if images
        else (index, text, images, *rest)
        for index, text, images, *rest in event_users
    ]
    # Goal edits have their own provenance and coexist with legacy input
    # events. Ordinary Codex input can appear in both event and response form.
    users = (typed_users or event_users or plain_users) + goals
    ordered = [
        (index, "user", text, images, "", stamp, model, effort)
        for index, text, images, stamp, model, effort in users
    ]
    ordered.extend(
        (index, "agent", text, [], phase, stamp, model, effort)
        for index, text, phase, stamp, model, effort in agents
    )
    for _, role, text, images, phase, stamp, model, effort in sorted(ordered):
        turn: dict[str, Any] = {"role": role, "text": text}
        if role == "user" and images:
            turn["_images"] = images
        if include_metadata:
            if phase:
                turn["phase"] = phase
            if stamp:
                turn["at"] = stamp
            if model:
                turn["model"] = model
            if effort:
                turn["effort"] = effort
        turns.append(turn)
    print(f"turns={len(turns)}", file=sys.stderr)
    return turns
