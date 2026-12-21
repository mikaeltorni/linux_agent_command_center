"""Shared pytest session hooks.

Mutes real tracker and agent-tts audio for the duration of a test run so
unmocked code paths that reach the tracker do not speak real announcements.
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
    """Point the OpenRouter summary cache and tracker state at fresh dirs.

    Keeps tests deterministic and offline: they never read a label cached by a
    previous run (which would skip a mocked API call) and never read or pollute
    the real tracker state dir (e.g. the hook-announcement dedup ledger), which
    would otherwise make state-touching paths order-dependent.
    Parameters: tmp_path - temporary test directory; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(tmp_path / "acc-projects.json"))
    monkeypatch.delenv("ACC_DEFAULT_WORKSPACE", raising=False)
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker-state"))
    # Skill discovery is intentionally filesystem-backed. Keep unrelated
    # runtime tests from inheriting the developer's live programming-prompts
    # checkout; tests that exercise discovery provide their own override.
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(tmp_path / "programming-prompts"))
    # A test run started from an ACC-launched agent shell inherits launch and
    # transfer state. Launch paths branch on it, so clear it to keep results
    # identical in a plain terminal and inside an agent window. Tests that
    # cover those branches set the variables explicitly through monkeypatch.
    for name in (
        "ACC_FEATURE_KEY",
        "ACC_LABEL",
        "ACC_SESSIONS",
        "ACC_SESSION_RUN",
        "ACC_TRANSFER_SOURCE_TMUX",
    ):
        monkeypatch.delenv(name, raising=False)

    print(None)

def pytest_sessionstart(session) -> None:
    """Mute tracker audio for the whole test session.

    Forces both the canonical ``ATTS_NO_AUDIO`` flag and the legacy
    ``ACC_TRACKER_NO_AUDIO`` flag so any delegated or in-process code
    path remains silent (clips are still generated/cached, never played, and
    the desktop fallback is suppressed too), regardless of the invoking
    shell's environment.

    Parameters: session - pytest session or None for a direct check.
    Returns: None.
    """
    print(f"session={session}", file=sys.stderr)
    os.environ["ATTS_NO_AUDIO"] = "1"
    os.environ["ACC_TRACKER_NO_AUDIO"] = "1"
    os.environ.setdefault("ACC_USE_EXTERNAL_KITTY_DESCRIPTION", "0")
    print(None, file=sys.stderr)
