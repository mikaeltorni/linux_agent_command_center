"""scripts/acc_token_usage.py — paths slice.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path




def tracker_state_dir(state_dir: Path | None = None) -> Path:
    """Return the ACC state directory that owns published token documents."""
    if state_dir is not None:
        return state_dir
    override = os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
    if override:
        return Path(override)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return Path("/nonexistent-acc-token-state")
    return Path.home() / ".local" / "state" / "codex-agent-tracker"


def daily_payload_path(state_dir: Path | None = None) -> Path:
    """Return the JSON document Phrase Automation reads for daily totals."""
    return tracker_state_dir(state_dir) / DAILY_PAYLOAD_FILENAME


def calendar_day(timestamp: float) -> str:
    """Return the local calendar day for a Unix epoch timestamp."""
    return datetime.fromtimestamp(timestamp).date().isoformat()


def harness_kind_for_root(name: str) -> str:
    """Map provider homes and retained usage identifiers to ACC harnesses.

    Parameters: name - native home basename or retained source label.
    Returns: harness kind, or an empty string for an unknown source.
    """
    print(f"name={name}")
    known = {
        ".codex-qwen": "qwen",
        ".codex-openrouter": "openrouter",
        ".codex-nvidia": "nvidia",
        ".codex-api": "api",
        ".grok": "grok",
        ".gemini": "gemini",
        "opencode": "opencode",
        "antigravity": "antigravity",
        "vibe-admin": "vibe",
    }
    result = known.get(name, "")
    if not result:
        result = next((kind for kind in ("codex", "claude", "cline") if name.startswith("." + kind)), "")
    print(result)
    return result
