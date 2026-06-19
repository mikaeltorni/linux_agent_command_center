"""Shared pytest session hooks.

Mutes real tracker audio for the duration of a test run so unmocked code paths
that reach the tracker do not speak real agent announcements.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
sys.path.insert(0, str(_SCRIPTS_DIR))


@pytest.fixture(autouse=True)
def _isolated_summary_cache(tmp_path, monkeypatch):
    """Point the OpenRouter summary cache at a fresh per-test directory.

    Keeps tests deterministic and offline: they never read a label cached by a
    previous run (which would skip a mocked API call) and never pollute the
    real tracker state dir.
    """
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))


def pytest_sessionstart(session) -> None:
    """Mute tracker audio for the whole test session.

    Sets ``CODEX_AGENT_TRACKER_NO_AUDIO`` so any code path that reaches the
    tracker during the run is silent (clips are still generated/cached, never
    played, and the desktop fallback is suppressed too).
    """
    os.environ.setdefault("CODEX_AGENT_TRACKER_NO_AUDIO", "1")
    os.environ.setdefault("AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION", "0")
