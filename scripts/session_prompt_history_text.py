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


def _text_content(content: Any) -> str:
    """Return human text parts and ignore image and tool-result blocks."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        if content.get("type") in {"text", "input_text", "output_text"}:
            return str(content.get("text") or "").strip()
        return ""
    if not isinstance(content, list):
        return ""
    parts = [
        str(part.get("text") or "")
        for part in content
        if isinstance(part, dict) and part.get("type") in {"text", "input_text", "output_text"}
    ]
    return "\n".join(part for part in parts if part).strip()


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


def compact_context_images(text):
    """Replace image attachment references with numbered inline image markers.

    Matches the reference shapes a session context text can carry:
    ``image file: <path>`` (Codex goal objectives), ``<image …>…</image>``
    and standalone ``<image …>`` tags (Codex/Vibe image attachments),
    ``[Image #N]`` placeholders with an optional ``: <path>`` suffix (Codex
    user-message text and goal objectives), and ``@``-mentions of image files
    (Vibe prompts).

    Parameters: text - goal or prompt text containing optional image references.
    Returns: readable text with adjacent image references grouped in order.
    """
    print(f"text={text}")
    pattern = re.compile(
        r"(?i)\bimage\s+file:\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z])"
        r"|<image\b[^>]*>.*?</image\s*>"
        r"|<image\b[^>]*/?>"
        r"|\[Image\s+#(\d+)\](?::\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))?"
        r"|@(?:'[^']*?\.(?:png|jpe?g|gif|webp|bmp)'|(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))"
    )
    matches = list(pattern.finditer(text))
    parts = []
    previous_end = 0
    previous_marker = False
    for count, match in enumerate(matches, 1):
        number = int(match.group(1)) if match.group(1) else count
        between = text[previous_end:match.start()]
        if previous_marker and not between.strip():
            parts[-1] += f",{number}"
        else:
            parts.append(between)
            parts.append(f"🖼 {number}")
        previous_end = match.end()
        previous_marker = True
    tail = text[previous_end:]
    if matches and tail and not tail[0].isspace() and tail[0].isalnum():
        tail = " " + tail
    parts.append(tail)
    result = "".join(parts)
    print(result)
    return result
