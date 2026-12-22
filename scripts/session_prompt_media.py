"""Count native image blocks in provider transcript content without exposing payloads."""

from __future__ import annotations

import sys
from typing import Any

from session_prompt_text import text_content as _text_content


def is_image_block(block: Any) -> bool:
    """Recognize one provider-neutral image content block.

    Parameters: block - decoded content part from Claude, Cline, Grok or Vibe.
    Returns: whether the block carries a native image attachment.
    """
    print(f"block_type={type(block).__name__}", file=sys.stderr)
    result = False
    if isinstance(block, dict):
        kind = block.get("type")
        if kind == "image":
            result = True
        elif kind == "resource":
            resource = block.get("resource")
            if isinstance(resource, dict):
                mime = str(resource.get("mimeType") or resource.get("mime_type") or "")
                result = mime.startswith("image/")
    print(result, file=sys.stderr)
    return result


def content_image_count(content: Any) -> int:
    """Count native image blocks in a content string, dict or ordered part list.

    Parameters: content - decoded message content from Claude, Cline, Grok or Vibe.
    Returns: number of image or image-resource blocks.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    if isinstance(content, list):
        result = sum(1 for block in content if is_image_block(block))
    else:
        result = 1 if is_image_block(content) else 0
    print(result, file=sys.stderr)
    return result


def codex_content_image_count(content: Any) -> int:
    """Count Codex response_item ``input_image`` parts in one user message.

    Parameters: content - decoded Codex user message content value.
    Returns: number of native input_image parts.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    result = 0
    if isinstance(content, list):
        result = sum(
            1 for part in content
            if isinstance(part, dict) and part.get("type") == "input_image"
        )
    print(result, file=sys.stderr)
    return result


def codex_event_image_count(payload: Any) -> int:
    """Count attachments recorded by one Codex event_msg user message.

    Codex uses ``local_images`` for clipboard paths and can retain the older
    ``images`` list, so the larger list is the number of attached images.

    Parameters: payload - decoded event_msg payload for a user_message event.
    Returns: number of native images recorded on the event.
    """
    print(f"payload_type={type(payload).__name__}", file=sys.stderr)
    counts = []
    if isinstance(payload, dict):
        for key in ("images", "local_images"):
            value = payload.get(key)
            if isinstance(value, list):
                counts.append(len(value))
    result = max(counts, default=0)
    print(result, file=sys.stderr)
    return result


def grok_content(content: Any) -> tuple[str, int]:
    """Read visible text and native image count from one Grok update content value.

    Parameters: content - Grok ``content`` mapping, part list or text string.
    Returns: visible text and number of image blocks.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    text = _text_content(content)
    images = content_image_count(content)
    print(f"text=<redacted length={len(text)}> images={images}", file=sys.stderr)
    return text, images


def grok_stream_content(content: Any) -> tuple[str, int]:
    """Read one streamed Grok chunk without trimming token-boundary whitespace.

    Parameters: content - one streamed Grok text, image or resource block.
    Returns: raw visible chunk text and number of image blocks.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    if isinstance(content, dict) and content.get("type") in {"text", "input_text", "output_text"}:
        text = str(content.get("text") or "")
    elif isinstance(content, str):
        text = content
    else:
        text = _text_content(content)
    images = content_image_count(content)
    print(f"text=<redacted length={len(text)}> images={images}", file=sys.stderr)
    return text, images
