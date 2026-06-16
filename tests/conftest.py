"""Shared pytest session hooks — test TTS voice overlay.

Implements the "Test TTS Voice Overlay" rule from AGENTS.md: when the test
suite runs, play the default robotic synth voice on top of any normal TTS so a
local human never mistakes automated test/development speech for production
operations.

Per request, the spoken text is project-aware — it announces
``"<project name> test"`` (e.g. "Agent command center test") rather than a bare
"test", with the project name derived dynamically from the repository folder so
the same hook speaks the correct name in any checkout. Playback uses the
robotic desktop synthesizer (espeak-ng, falling back to spd-say) and is fired
asynchronously so it overlaps normal TTS instead of blocking the run. It is
best-effort and never fails the suite.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
sys.path.insert(0, str(_SCRIPTS_DIR))


def _test_overlay_text() -> str:
    """Return the project-aware announcement, e.g. ``"Agent command center test"``."""
    from tracker_project_context import human_project_name, test_run_message_for_project

    project_name = human_project_name(str(_REPO_ROOT))
    return test_run_message_for_project(project_name)


def _speak_async(text: str) -> None:
    """Speak ``text`` with the robotic desktop synth without blocking the run."""
    # espeak-ng first: it is the canonical robotic test voice; spd-say is a
    # broader fallback. Popen (not run) keeps the overlay simultaneous with
    # normal TTS rather than serializing in front of it.
    if shutil.which("espeak-ng"):
        cmd = ["espeak-ng", text]
    elif shutil.which("spd-say"):
        cmd = ["spd-say", text]
    else:
        return
    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def pytest_sessionstart(session) -> None:
    """Play the project-aware robotic test-voice overlay when the run begins.

    Also suppresses real tracker audio for the rest of the session so unmocked
    code paths that reach the tracker (e.g. notify_agent subprocess tests) do
    not speak production TTS on top of the overlay — the overlay is the single
    intentional sound a test run makes.
    """
    os.environ.setdefault("CODEX_AGENT_TRACKER_NO_AUDIO", "1")
    if os.environ.get("AGENT_COMMAND_CENTER_NO_TEST_TTS"):
        return
    try:
        _speak_async(_test_overlay_text())
    except Exception:
        # The overlay is a safety nicety; never let it break the test session.
        pass
