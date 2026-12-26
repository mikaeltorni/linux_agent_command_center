"""agent_status_publisher.py — runtime source digests, state dir and snapshot paths.
"""
from __future__ import annotations


import hashlib
import os
import re
from pathlib import Path
from typing import Any, Callable, Mapping

import agent_phase_resolve as _agent_phase_resolve_module
import kitty_outline as _kitty_outline_module
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
)




def _source_digest(path: Path) -> str:
    """Return a compact content digest for one loaded runtime source file."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


_RUNTIME_SOURCE_PATHS = {
    "publisher": Path(__file__).resolve(),
    "phase_resolver": Path(_agent_phase_resolve_module.__file__).resolve(),
    "outline": Path(_kitty_outline_module.__file__).resolve(),
}
_LOADED_RUNTIME_DIGESTS = {
    name: _source_digest(path) for name, path in _RUNTIME_SOURCE_PATHS.items()
}


def _combined_digest(digests: dict[str, str]) -> str:
    """Return one stable digest for a named set of runtime source digests."""
    payload = "\n".join(f"{name}:{digests[name]}" for name in sorted(digests))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

_STATUS_LINE_RE = re.compile(
    r"("
    r"bypass permissions|"
    r"for agents|"
    r"^\s*⏵|"
    r"^[─━\-=]{8,}|"
    r"\d+\.\d*k/\d+\.\d*k|"
    r"\$\d+\.\d+\s*$|"
    r"^\s*✻\s+\w+\s+for\s+\d+[smhd]|"
    r"^\s*◎\s*/goal\s+active\s+\(|"
    r"^\s*•\s+You have \d+ usage limit reset available\.|"
    r"^\s*•\s+(?:Working|Waiting)\s+\(|"
    r"^\s*(?:(?:New(?: activity)?\s*·\s*)?↓\s+(?:Back to bottom|Bottom)(?:\s*·\s*esc)?|(?:↓\s*)?Jump to bottom(?:\s*\(click\))?(?:\s*·\s*esc)?|(?:↓\s*)?Scroll to bottom(?:\s*·\s*esc)?|↓)\s*$|"
    r"^\s*(?:Earlier messages available\.\s+)?(?:enter/)?esc latest\s*·\s*\?\s*(?:for\s+)?shortcuts\b|"
    r"^\s*Selecting text\s*·\s*esc cancel\s*$|"
    r"^\s*\?\s+for shortcuts(?:\s+(?:Pursuing goal\b.*|⚠\s+\d+\s+warnings?\s+·\s+f2 to view))?\s*$"
    r")",
    re.MULTILINE | re.IGNORECASE,
)

# Module-level outline sync so the helper process survives across monitor ticks.
_outline_sync: KittyOutlineSync | None = None
_pane_activity: dict[str, dict[str, Any]] = {}
_published_phases: dict[str, tuple[str, str]] = {}


def default_state_dir() -> Path:
    """Return the tracker state directory."""
    return Path(
        os.environ.get(
            "ACC_TRACKER_STATE_DIR",
            Path.home() / ".local/state/codex-agent-tracker",
        )
    )
