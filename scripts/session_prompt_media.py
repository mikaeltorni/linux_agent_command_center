"""Read native image blocks in provider transcript content without logging payloads."""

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


def source_text(value: Any, mime: str = "image/png") -> str:
    """Normalize one recorded attachment value.

    Parameters: value - path, URL, base64 mapping or file mapping; mime - fallback media type.
    Returns: data URL, file URL or path, or empty when only its presence is recorded.
    """
    print(f"value_type={type(value).__name__} mime={mime}", file=sys.stderr)
    result = ""
    if isinstance(value, str):
        result = value
    elif isinstance(value, dict):
        mime = next((str(value[key]) for key in ("media_type", "mediaType", "mimeType", "mime_type", "mime")
                     if value.get(key)), mime)
        payload = value.get("data") or value.get("blob")
        if isinstance(payload, str):
            result = payload if payload.startswith("data:") else f"data:{mime};base64,{payload}"
        else:
            for key in ("source", "image_url", "url", "uri", "path"):
                if result := source_text(value.get(key), mime):
                    break
    print(f"source=<redacted length={len(result)}>", file=sys.stderr)
    return result


def content_image_sources(content: Any) -> list[str]:
    """Read native image blocks from a content string, dict or ordered part list.

    Parameters: content - decoded message content from Claude, Cline, Grok or Vibe.
    Returns: one source per image block, empty where only its presence is recorded.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    blocks = content if isinstance(content, list) else [content]
    result = [
        source_text(block["resource"] if block.get("type") == "resource" else block)
        for block in blocks if is_image_block(block)
    ]
    print(f"images={len(result)}", file=sys.stderr)
    return result


def codex_content_image_sources(content: Any) -> list[str]:
    """Read Codex response_item ``input_image`` parts in one user message.

    Parameters: content - decoded Codex user message content value.
    Returns: one source per native input_image part.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    result = []
    if isinstance(content, list):
        result = [
            source_text(part.get("image_url")) for part in content
            if isinstance(part, dict) and part.get("type") == "input_image"
        ]
    print(f"images={len(result)}", file=sys.stderr)
    return result


def codex_event_image_sources(payload: Any) -> list[str]:
    """Read attachments recorded by one Codex event_msg user message.

    Codex uses ``local_images`` for clipboard paths and can retain the older
    ``images`` list, so the larger list describes the attached images.

    Parameters: payload - decoded event_msg payload for a user_message event.
    Returns: one source per native image recorded on the event.
    """
    print(f"payload_type={type(payload).__name__}", file=sys.stderr)
    result: list[str] = []
    if isinstance(payload, dict):
        for key in ("images", "local_images"):
            value = payload.get(key)
            if isinstance(value, list) and len(value) > len(result):
                result = [source_text(item) for item in value]
    print(f"images={len(result)}", file=sys.stderr)
    return result


def grok_content(content: Any) -> tuple[str, list[str]]:
    """Read visible text and native images from one Grok update content value.

    Parameters: content - Grok ``content`` mapping, part list or text string.
    Returns: visible text and image block sources.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    text = _text_content(content)
    images = content_image_sources(content)
    print(f"text=<redacted length={len(text)}> images={len(images)}", file=sys.stderr)
    return text, images


def grok_stream_content(content: Any) -> tuple[str, list[str]]:
    """Read one streamed Grok chunk without trimming token-boundary whitespace.

    Parameters: content - one streamed Grok text, image or resource block.
    Returns: raw visible chunk text and image block sources.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    if isinstance(content, dict) and content.get("type") in {"text", "input_text", "output_text"}:
        text = str(content.get("text") or "")
    elif isinstance(content, str):
        text = content
    else:
        text = _text_content(content)
    images = content_image_sources(content)
    print(f"text=<redacted length={len(text)}> images={len(images)}", file=sys.stderr)
    return text, images
