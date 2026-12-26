"""Extract visible text from provider-neutral transcript content payloads."""

from __future__ import annotations

import math
import sys
import unicodedata
from typing import Any

import acc_native


_TEXT_TYPES = {"text", "input_text", "output_text"}


def _is_decoded_json(value: Any, active: set[int] | None = None) -> bool:
    """Check exact decoded-JSON types recursively, rejecting cycles and subclasses.

    Parameters: value - candidate value; active - identities of ancestor containers.
    Returns: whether every value and dictionary key is standard finite JSON data.
    """
    print(
        f"value_type={type(value).__name__} active_depth={len(active) if active is not None else 0}",
        file=sys.stderr,
    )
    if value is None or type(value) in (bool, int, str):
        result = True
    elif type(value) is float:
        result = math.isfinite(value)
    elif type(value) in (list, dict):
        active = set() if active is None else active
        identity = id(value)
        if identity in active:
            result = False
        else:
            active.add(identity)
            if type(value) is list:
                result = all(_is_decoded_json(item, active) for item in value)
            else:
                result = all(
                    type(key) is str and _is_decoded_json(item, active)
                    for key, item in value.items()
                )
            active.remove(identity)
    else:
        result = False
    print(f"result={result} value_type={type(value).__name__}", file=sys.stderr)
    return result


def _python_text_content(content: Any) -> str:
    """Preserve behavior for Python objects outside standard decoded JSON.

    Parameters: content - non-JSON transcript message content string, dict or list.
    Returns: visible text joined in provider order, or empty when none exists.
    """
    print(f"content_type={type(content).__name__} fallback=True", file=sys.stderr)
    result = ""
    if isinstance(content, str):
        result = content.strip()
    elif isinstance(content, dict):
        if content.get("type") in _TEXT_TYPES:
            result = str(content.get("text") or "").strip()
    elif isinstance(content, list):
        parts = [
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") in _TEXT_TYPES
        ]
        result = "\n".join(part for part in parts if part).strip()
    print(f"text_length={len(result)} fallback=True", file=sys.stderr)
    return result


def text_content(content: Any) -> str:
    """Return human text parts while ignoring image and tool-result blocks.

    Standard JSON payloads use the native owner and the running Python Unicode
    version. Non-JSON objects and non-finite numbers retain the Python fallback.

    Parameters: content - decoded transcript message content string, dict or list.
    Returns: visible text joined in provider order, or empty when none exists.
    """
    print(
        f"content_type={type(content).__name__} version={unicodedata.unidata_version}",
        file=sys.stderr,
    )
    if _is_decoded_json(content):
        result = acc_native.call(
            None,
            "prompt_text",
            content=content,
            unicode_version=unicodedata.unidata_version,
        )
    else:
        result = _python_text_content(content)
    print(f"text_length={len(result)}", file=sys.stderr)
    return result
