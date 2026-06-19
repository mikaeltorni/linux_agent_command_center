"""Tests for the pytest TTS development overlay."""

from __future__ import annotations

from pathlib import Path

import conftest


def test_play_test_tts_overlay_uses_openrouter_summary_voice(monkeypatch, tmp_path):
    """The test overlay should speak the dedicated phrase with the reserved voice."""
    codex_home = tmp_path / "codex"
    tts_dir = codex_home / "tts"
    tts_dir.mkdir(parents=True)
    (tts_dir / "kokoro-v1.0.onnx").write_text("", encoding="utf-8")
    (tts_dir / "voices-v1.0.bin").write_text("", encoding="utf-8")
    tracker = tmp_path / "codex-agent-tracker"
    tracker.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    calls = []

    def fake_popen(cmd, **kwargs):
        """Capture the tracker voice subprocess without launching audio."""
        calls.append((cmd, kwargs))

        class _Process:
            """Minimal process object returned by the Popen stub."""
            pass

        return _Process()

    monkeypatch.setattr(conftest, "_TRACKER", tracker)
    monkeypatch.setattr(conftest.shutil, "which", lambda name: "/usr/bin/uvx" if name == "uvx" else None)
    monkeypatch.setattr(conftest.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TEST_TTS_CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_NO_AUDIO", "1")

    conftest._play_test_tts_overlay()

    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert cmd[cmd.index("--text") + 1] == "OPENROUTER API SUMMARY testing"
    assert cmd[cmd.index("--voice") + 1] == "af_nova"
    assert cmd[cmd.index("--codex-home") + 1] == str(codex_home)
    assert "CODEX_AGENT_TRACKER_NO_AUDIO" not in kwargs["env"]
    assert kwargs["env"]["AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE"] == "0"


def test_play_test_tts_overlay_can_be_disabled(monkeypatch):
    """Developers can opt out explicitly when an environment cannot play audio."""
    calls = []
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TEST_TTS", "0")
    monkeypatch.setattr(conftest.subprocess, "Popen", lambda *args, **kwargs: calls.append(args))

    conftest._play_test_tts_overlay()

    assert calls == []
