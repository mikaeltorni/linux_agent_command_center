#!/usr/bin/env python3
"""Tests for Agent Command Center tracker runtime helpers.

Components:
  - load_tracker_module(): Imports the executable tracker script as a module.
  - test_agent_metadata_env_accepts_display_override(): Verifies command labels.
  - test_prompt_from_args_preserves_parentheses(): Verifies shell-safe prompt text.

These tests exercise pure helper behavior only; they do not launch agents or
touch the user's installed tracker state.
"""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker_module():
    """Import the executable tracker script for direct helper testing.

    Returns:
        Loaded Python module object for scripts/codex-agent-tracker.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_runtime", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_runtime", loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_metadata_env_accepts_display_override(monkeypatch):
    """CA and CR launches should be able to announce command-specific labels."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "codex",
        "/repo",
        2,
        "Example Project",
        3,
        display="Code Assistant",
    )

    assert env["CODEX_AGENT_DISPLAY"] == "Code Assistant"
    assert env["CODEX_AGENT_LABEL"] == "Example Project instance 3"
    assert env["CODEX__TTS_VOICE"] == "af_test"


def test_prompt_from_args_preserves_parentheses(monkeypatch):
    """Prompt parsing should preserve parentheses passed as command arguments."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")

    prompt = tracker.prompt_from_args_or_stdin(["fix", "ca", "(keep", "this)"])

    assert prompt == "fix ca (keep this)"
