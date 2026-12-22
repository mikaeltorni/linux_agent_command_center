"""scripts/session_prompt_history.py — prompts slice.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable




@lru_cache(maxsize=32)
def _vibe_journal_prompt(path: Path, modified_ns: int, size: int) -> tuple[str, int]:
    """Read the latest human prompt and image count from one journal segment.

    Parameters: path - journal segment; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: prompt text and image count, or empty text and zero for a segment without a prompt.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}", file=sys.stderr)
    content = []
    for record in _records([path]):
        if record.get("type") != "core_input":
            continue
        command: Any = record
        for key in ("payload", "input", "command"):
            command = command.get(key) if isinstance(command, dict) else None
        if isinstance(command, dict) and command.get("type") == "user_message":
            blocks = command.get("content")
            if isinstance(blocks, list):
                content = [block for block in blocks if isinstance(block, dict)]
    images = 0
    for block in content:
        resource = block.get("resource")
        if block.get("type") == "image" or (
            block.get("type") == "resource" and isinstance(resource, dict)
            and str(resource.get("mimeType") or "").startswith("image/")
        ):
            images += 1
    result = _text_content(content), images
    print(f"text=<redacted length={len(result[0])}> images={images}", file=sys.stderr)
    return result


def vibe_prompt_context(entry: dict[str, Any]) -> tuple[bool, str, int]:
    """Read the latest Vibe prompt for session status, retaining native image counts.

    Parameters: entry - ACC registry row for the exact Vibe conversation.
    Returns: whether the prompt is a goal, its display text with image markers, and its number of native images.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')}", file=sys.stderr)
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    saved_path = Path(str(entry.get("vibe_transcript_path") or ""))
    files = _transcript_files(entry)
    if saved_path.is_absolute() and saved_path.name == runtime_id:
        saved_journal = sorted((saved_path / "journal").glob("*.jsonl"))
        if saved_journal:
            files = saved_journal
    text, images = "", 0
    for path in reversed(files):
        if path.suffix != ".jsonl":
            continue
        try:
            stamp = path.stat()
        except OSError:
            continue
        text, images = _vibe_journal_prompt(path, stamp.st_mtime_ns, stamp.st_size)
        if text or images:
            break
    if not text and not images:
        prompts = [prompt for prompt, _ in _recorded_prompts(entry)]
        text = prompts[-1] if prompts else ""
    text = _clean_history_prompt(text, "vibe", native_images=images)
    is_goal = text.startswith(VIBE_GOAL_PREFIX)
    if transfer_extra_instructions(text) is not None:
        # The handoff is generated text: preview what the user last wrote instead.
        prompts = prompts_for_session(entry)
        text = prompts[-1] if prompts else ""
        is_goal = False
    result = is_goal, text.removeprefix(VIBE_GOAL_PREFIX).strip(), images
    print(f"is_goal={is_goal} text=<redacted length={len(result[1])}> images={images}", file=sys.stderr)
    return result
