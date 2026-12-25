"""scripts/session_prompt_history.py — vibe_goal slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Iterable
import acc_native




def vibe_goal_for_session(entry: dict[str, Any]) -> str:
    """Return the active goal objective of a Vibe session launched in goal mode.

    Parameters: entry - ACC registry row for one session.
    Returns: the objective after the ``Goal:`` prefix of the latest prompt, or an empty string when the session is not a goal-driven Vibe session.
    """
    print(f"entry={entry}")
    result = ""
    if str(entry.get("kind") or "").strip().lower() == "vibe":
        is_goal, text, _ = vibe_prompt_context(entry)
        if is_goal:
            result = text
    print(result)
    return result


def _codex_history_turns(
    files: Iterable[Path], *, include_metadata: bool, include_agent: bool,
) -> list[dict[str, Any]]:
    """Select user and assistant history from Codex transcripts in record order.

    Parameters: files - rollout files; include_metadata - keep turn details; include_agent - keep replies.
    Returns: turns with optional metadata; user turns keep the sources of their images.
    """
    print(f"files={files} include_metadata={include_metadata} include_agent={include_agent}", file=sys.stderr)
    result = acc_native.call(
        logger, "codex_turns", files=[str(path) for path in files],
        metadata=include_metadata, agent=include_agent,
    )
    print(f"turns={len(result)}", file=sys.stderr)
    return result
