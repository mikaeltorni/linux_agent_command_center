"""scripts/acc_token_usage.py — parse slice.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path




def parse_timestamp(value: object) -> float | None:
    """Convert a CLI timestamp to Unix epoch seconds."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 1e12:
                timestamp /= 1000.0
            return timestamp
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (OverflowError, OSError, ValueError):
        return None
    return None


def project_key(cwd: object) -> str:
    """Resolve a session cwd; map sibling project worktrees to their live repo."""
    if not isinstance(cwd, str) or not cwd.startswith("/"):
        return ""
    path = Path(cwd).resolve(strict=False)
    parts = path.parts
    if ".worktrees" in parts:
        index = parts.index(".worktrees")
        if len(parts) > index + 1:
            return str(Path(*parts[:index]) / parts[index + 1])
    return str(path)


def resolve_usage_home(home: Path | None = None) -> Path:
    """Return the home directory whose CLI histories should be scanned.

    Pytest must not walk the developer's real ``~/.codex`` trees. Callers that
    need a fixture home pass it explicitly.

    Args:
        home: Explicit scan root. ``None`` uses ``Path.home()`` outside tests.

    Returns:
        Directory to glob for CLI history files.
    """
    if home is not None:
        return home
    if os.environ.get("PYTEST_CURRENT_TEST"):
        logger.debug("token scan using empty home under pytest")
        return Path("/nonexistent-acc-token-usage-home")
    return Path.home()
