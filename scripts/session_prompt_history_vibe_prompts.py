"""scripts/session_prompt_history.py — vibe_prompts slice.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from session_prompt_cache import unchanged_items
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_session_files,
)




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
    if valid_runtime_id and kind == "opencode":
        prompts = _opencode_prompts(runtime_id, env)
    elif kind in CODEX_TRANSCRIPT_KINDS:
        prompts = unchanged_items("codex", _transcript_files(entry), lambda files: [
            (turn["text"], turn.get("_images") or [])
            for turn in _codex_history_turns(files, include_metadata=False, include_agent=False)
        ])
    elif kind in {"antigravity", "claude", "cline", "grok", "vibe"}:
        prompts = [
            (turn["text"], turn.get("_images") or [])
            for turn in _harness_turns(kind, entry, include_agent=False)
        ]
        if not prompts:
            launch_images = antigravity_launch_images(entry)
            if launch_images:
                prompts = [(str(entry.get("copy_prompt") or ""), launch_images)]
    else:
        prompts = []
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
