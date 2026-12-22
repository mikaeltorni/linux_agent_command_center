"""scripts/session_prompt_history.py — text slice.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Iterable




def _timestamp_text(value: Any) -> str:
    """Normalize a transcript timestamp to UTC, or return empty if unavailable."""
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            parsed = datetime.fromtimestamp(seconds, timezone.utc)
        elif isinstance(value, str) and value.strip():
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return ""
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (OverflowError, ValueError, OSError):
        return ""


def _metadata_text(value: Any) -> str:
    """Normalize one transcript metadata value to a safe single display line."""
    return " ".join(str(value or "").split())


_CODEX_LOCAL_IMAGE_TAG = re.compile(r'<image name=\[Image #\d+\] path=".*">', re.DOTALL)


def _codex_user_text(content: Any) -> str:
    """Read Codex user text without the framing around native image parts.

    Parameters: content - Codex user message content, including text and native images.
    Returns: user text and any visible image labels, preserving literal markup outside attachments.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    if isinstance(content, list):
        framing = set()
        for index in range(1, len(content) - 1):
            opening, image, closing = content[index - 1:index + 2]
            if not all(isinstance(part, dict) for part in (opening, image, closing)):
                continue
            if (image.get("type") == "input_image"
                    and closing.get("type") == "input_text" and closing.get("text") == "</image>"
                    and opening.get("type") == "input_text"):
                tag = opening.get("text")
                if isinstance(tag, str) and (tag == "<image>" or _CODEX_LOCAL_IMAGE_TAG.fullmatch(tag)):
                    framing.update((index - 1, index + 1))
        content = [part for index, part in enumerate(content) if index not in framing]
    text = _text_content(content)
    print(f"text_length={len(text)}", file=sys.stderr)
    return text


