"""Extract visible text from provider-neutral transcript content payloads."""

from __future__ import annotations

import sys
from typing import Any


def text_content(content: Any) -> str:
    """Return human text parts while ignoring image and tool-result blocks.

    Parameters: content - decoded transcript message content string, dict or list.
    Returns: visible text joined in provider order, or empty when none exists.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    result = ""
    if isinstance(content, str):
        result = content.strip()
    elif isinstance(content, dict):
        if content.get("type") in {"text", "input_text", "output_text"}:
            result = str(content.get("text") or "").strip()
    elif isinstance(content, list):
        parts = [
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") in {"text", "input_text", "output_text"}
        ]
        result = "\n".join(part for part in parts if part).strip()
    print(f"text_length={len(result)}", file=sys.stderr)
    return result
