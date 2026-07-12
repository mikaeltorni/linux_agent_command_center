"""Tests for the repository-wide pytest runtime environment."""

import os

from conftest import pytest_sessionstart


def test_pytest_session_start_forces_agent_tts_no_audio(monkeypatch):
    """Pytest must never inherit audio playback enabled from the shell."""
    monkeypatch.setenv("ATTS_NO_AUDIO", "0")

    pytest_sessionstart(None)

    assert os.environ["ATTS_NO_AUDIO"] == "1"
