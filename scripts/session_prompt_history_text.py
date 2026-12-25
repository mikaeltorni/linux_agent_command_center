"""scripts/session_prompt_history.py — text slice.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Any, Callable, Iterable




def _timestamp_text(value: Any) -> str:
    """Normalize a transcript timestamp to UTC, or return empty if unavailable."""
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            parsed = datetime.fromtimestamp(seconds, timezone.utc)
        elif isinstance(value, str) and value.strip():
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return ""
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (OverflowError, ValueError, OSError):
        return ""


def _metadata_text(value: Any) -> str:
    """Normalize one transcript metadata value to a safe single display line."""
    return " ".join(str(value or "").split())
