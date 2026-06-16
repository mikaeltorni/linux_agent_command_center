"""Shared pytest session hooks.

Mutes real tracker audio for the duration of a test run so unmocked code
paths that reach the tracker (e.g. the notify_agent subprocess tests) stay
silent. Running the suite makes no sound of its own — project/workspace
announcements come only from the normal runtime hooks, never the tests.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
sys.path.insert(0, str(_SCRIPTS_DIR))


def pytest_sessionstart(session) -> None:
    """Mute tracker audio for the whole test session.

    Sets ``CODEX_AGENT_TRACKER_NO_AUDIO`` so any code path that reaches the
    tracker during the run is silent (clips are still generated/cached, never
    played, and the desktop fallback is suppressed too).
    """
    os.environ.setdefault("CODEX_AGENT_TRACKER_NO_AUDIO", "1")
