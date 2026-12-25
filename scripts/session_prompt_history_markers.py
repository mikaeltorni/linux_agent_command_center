"""scripts/session_prompt_history.py — markers slice.
"""
from __future__ import annotations

import sys

import acc_native

VIBE_GOAL_PREFIX = "Goal: "


def _clean_history_prompt(text: str, kind: str, native_images: int = 0) -> str:
    """Remove recognized launch and provider wrappers from one extracted user turn.

    Parameters: text - extracted transcript or launch text; kind - native harness;
        native_images - number of native image blocks recorded with this turn.
    Returns: user text with internal formatting intact and visible image markers, or empty for an automatic turn.
    """
    print(f"text=<redacted length={len(text)}> kind={kind} native_images={native_images}", file=sys.stderr)
    result = acc_native.call(logger, "clean_prompt", text=text, kind=kind, images=native_images)
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result
