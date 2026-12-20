"""scripts/session_worktree.py — kinds slice.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path




_PROVIDER_TRANSCRIPT_KINDS = frozenset({"claude", "grok", "vibe", "antigravity"})
_SEQUENCED_PROVIDER_KINDS = frozenset({"claude", "vibe", "antigravity"})


def _provider_home_for_kind(kind: str, codex_home: str = "") -> str:
    """Return the transcript home used as the scan-cache key for ``kind``.

    Parameters: kind - ACC agent kind; codex_home - optional Codex or Vibe home override.
    Returns: resolved transcript home directory path, or codex_home when no provider-specific home applies.
    """
    print(f"kind={kind} codex_home={codex_home}", file=sys.stderr)
    normalized = (kind or "").strip().lower()
    if normalized == "claude":
        result = str(
            Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        )
    elif normalized == "grok":
        result = str(Path(os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser())
    elif normalized == "vibe":
        result = str(
            Path(
                os.environ.get("VIBE_HOME") or codex_home or Path.home() / ".vibe"
            ).expanduser()
        )
    elif normalized == "antigravity":
        result = str(
            Path(
                os.environ.get("ANTIGRAVITY_HOME")
                or Path.home() / ".gemini" / "antigravity-cli"
            ).expanduser()
        )
    else:
        result = codex_home or ""
    print(result, file=sys.stderr)
    return result


def _resolved_project_path(project_path: str) -> str:
    """Return the expanded, resolved project path used as a cache key."""
    fallback = Path(project_path).expanduser()
    try:
        return str(fallback.resolve())
    except OSError:
        return str(fallback)
