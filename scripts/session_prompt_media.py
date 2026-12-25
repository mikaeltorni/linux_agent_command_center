"""Read native image blocks in provider transcript content without logging payloads."""

from __future__ import annotations

import sys
from typing import Any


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
