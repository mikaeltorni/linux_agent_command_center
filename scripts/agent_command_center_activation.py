#!/usr/bin/env python3
"""Compatibility boundary for the retired ACC prompt-injection helper.

Programming prompts are now managed natively by ``programming_prompts.py``.
This module remains importable for older installed wrappers, but it never reads
or appends a skill command to a user prompt.
"""

from __future__ import annotations

from collections.abc import Callable


LogFunction = Callable[[str], None]


def inject_programming_instructions(
    prompt: str,
    project_path: str,
    *,
    kind: str = "codex",
    append_log: LogFunction | None = None,
    **_kwargs,
) -> str:
    """Return ``prompt`` unchanged for compatibility with older callers.

    Args:
        prompt: User text passed to a harness.
        project_path: Retained compatibility parameter; not inspected.
        kind: Retained compatibility parameter; no runtime-specific directive
            is generated.
        append_log: Optional tracker logger receiving one disabled diagnostic.

    Returns:
        The original prompt without any programming-skill invocation.
    """
    del project_path, kind
    if append_log is not None:
        append_log("programming prompt command injection disabled")
    return prompt
