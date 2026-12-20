"""scripts/session_worktree.py — tools slice.
"""
from __future__ import annotations


import json
from typing import Any, Iterable




def _absolute_paths_from_value(value: Any) -> Iterable[str]:
    """Yield absolute paths embedded in a structured tool-input value."""
    if isinstance(value, dict):
        for child in value.values():
            yield from _absolute_paths_from_value(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _absolute_paths_from_value(child)
        return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None and parsed != value:
        yield from _absolute_paths_from_value(parsed)
    for match in _ABS_PATH_RE.finditer(value):
        yield match.group(0)


def _claude_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield only executed Claude tool inputs, excluding messages and outputs."""
    message = record.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    for item in content:
        if isinstance(item, dict) and item.get("type") == "tool_use":
            yield item.get("input")


def _grok_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield Grok tool-call inputs while excluding streamed results/output."""
    tool_calls = record.get("tool_calls")
    if isinstance(tool_calls, list):
        for call in tool_calls:
            if isinstance(call, dict):
                yield call.get("arguments")

    params = record.get("params")
    update = params.get("update") if isinstance(params, dict) else record.get("update")
    if isinstance(update, dict) and update.get("sessionUpdate") == "tool_call":
        yield update.get("rawInput")
