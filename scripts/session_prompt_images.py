"""Turn attached-image launch context and prompt placeholders into visible markers."""
from __future__ import annotations

import sys

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)

IMAGE_CONTEXT_HEADER = (
    "The user-provided image attachments below are part of this task. Before solving it, "
    "inspect every path below with your image or file-reading tool:"
)


def compact_context_images(text: str, *, include_tags: bool = True) -> str:
    """Replace attachment references with numbered inline markers.

    Parameters: text - goal or prompt text containing optional image references;
        include_tags - also replace literal ``<image …>`` markup.
    Returns: readable text with adjacent image references grouped in order.
    """
    print(f"text=<redacted length={len(text)}> include_tags={include_tags}", file=sys.stderr)
    result = acc_native.call(logger, "compact_images", text=text, tags=include_tags)
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def compact_context_preview(text: str, limit: int = 240) -> str:
    """Compact one status preview and retain any trailing image marker within the limit.

    Parameters: text - goal or prompt preview source; limit - maximum returned characters.
    Returns: whitespace-normalized text with image references compacted and bounded.
    """
    print(f"text=<redacted length={len(text)}> limit={limit}", file=sys.stderr)
    result = acc_native.call(logger, "preview_prompt", text=text, limit=limit)
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def history_prompt_identity(text: str) -> str:
    """Normalize a prompt for matching the saved launch prompt against transcript turns.

    Parameters: text - cleaned user prompt possibly containing image markers.
    Returns: prompt text with image markers removed and outer whitespace trimmed.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    result = acc_native.call(logger, "prompt_identity", text=text)
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result
