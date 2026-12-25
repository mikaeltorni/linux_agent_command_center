"""scripts/session_prompt_history.py — read each provider's transcript as conversation turns."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _provider_turns(kind: str, entry: dict[str, Any], *, include_metadata: bool) -> list[dict[str, Any]]:
    """Read one session's turns in its provider's format.

    Parameters: kind - session kind; entry - exact registered session; include_metadata - retain per-turn details.
    Returns: turns in order; the recorded prompts when the provider keeps no readable transcript.
    """
    if kind in CODEX_TRANSCRIPT_KINDS:
        return _codex_history_turns(
            _transcript_files(entry), include_metadata=include_metadata, include_agent=True,
        )
    if kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "").strip() or assigned_runtime_session_id(entry)
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            return _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
        return []
    turns = [
        turn if include_metadata else {key: value for key, value in turn.items() if key not in {"at", "phase"}}
        for turn in _harness_turns(kind, entry, include_agent=True)
    ]
    if kind in {"claude", "cline", "grok", "vibe"}:
        return turns
    return turns or [{"role": "user", "text": text, "_images": images}
                     for text, images in _recorded_prompts(entry)]
