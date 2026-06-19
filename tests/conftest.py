"""Shared pytest session hooks.

Plays the dedicated test TTS marker once at session start, then mutes
production tracker audio for the duration of the run so unmocked code paths
that reach the tracker do not speak real agent announcements.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
_TRACKER = _SCRIPTS_DIR / "codex-agent-tracker"
sys.path.insert(0, str(_SCRIPTS_DIR))

from tracker_project_context import TEST_TTS_MESSAGE, TEST_TTS_VOICE


@pytest.fixture(autouse=True)
def _isolated_summary_cache(tmp_path, monkeypatch):
    """Point the OpenRouter summary cache at a fresh per-test directory.

    Keeps tests deterministic and offline: they never read a label cached by a
    previous run (which would skip a mocked API call) and never pollute the
    real tracker state dir.
    """
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))


def pytest_sessionstart(session) -> None:
    """Play the test voice overlay, then mute production tracker audio.

    The overlay uses the OpenRouter API summary warning voice, which is already
    reserved away from the console voices. Production tracker audio is then
    muted for the rest of the run so unmocked code paths cannot speak real agent
    announcements during tests.
    """
    _play_test_tts_overlay()
    os.environ.setdefault("CODEX_AGENT_TRACKER_NO_AUDIO", "1")


def _play_test_tts_overlay() -> None:
    """Play the audible pytest overlay with the dedicated test voice."""
    if os.environ.get("AGENT_COMMAND_CENTER_TEST_TTS", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    codex_home = _test_tts_codex_home()
    tts_dir = codex_home / "tts"
    if not _TRACKER.is_file() or not shutil.which("uvx"):
        return
    if not (tts_dir / "kokoro-v1.0.onnx").is_file() or not (tts_dir / "voices-v1.0.bin").is_file():
        return
    env = os.environ.copy()
    env.pop("CODEX_AGENT_TRACKER_NO_AUDIO", None)
    env["AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE"] = "0"
    try:
        subprocess.Popen(
            [
                sys.executable,
                str(_TRACKER),
                "voice",
                "--text",
                TEST_TTS_MESSAGE,
                "--voice",
                os.environ.get("AGENT_COMMAND_CENTER_TEST_TTS_VOICE", TEST_TTS_VOICE),
                "--codex-home",
                str(codex_home),
            ],
            cwd=str(_REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return


def _test_tts_codex_home() -> Path:
    """Return the Codex home whose Kokoro assets back the test overlay."""
    configured = os.environ.get("AGENT_COMMAND_CENTER_TEST_TTS_CODEX_HOME") or os.environ.get("CODEX_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".codex"
