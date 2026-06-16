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


def _with_workspace_suffix(text: str) -> str:
    """Append the tracker's "on workspace N" suffix, reusing its shared helper.

    Loads ``scripts/codex-agent-tracker`` (an extension-less script) the same
    way the runtime tests do and calls its ``with_workspace_suffix`` so the
    overlay ends with the workspace the way every other announcement does.
    Best-effort: returns the text unchanged if the helper is unavailable.
    """
    try:
        import importlib.util
        from importlib.machinery import SourceFileLoader

        tracker_path = _SCRIPTS_DIR / "codex-agent-tracker"
        loader = SourceFileLoader("codex_agent_tracker_runtime", str(tracker_path))
        spec = importlib.util.spec_from_loader("codex_agent_tracker_runtime", loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module.with_workspace_suffix(text)
    except Exception:
        return text


def _test_overlay_text() -> str:
    """Return the announcement, e.g. ``"Agent command center test on workspace 4"``."""
    from tracker_project_context import human_project_name, test_run_message_for_project

    project_name = human_project_name(str(_REPO_ROOT))
    return _with_workspace_suffix(test_run_message_for_project(project_name))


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
