#!/usr/bin/env python3
"""Shared helpers, fixtures, and constants for the test_agent_tracker_runtime test modules.

Split out of tests/test_agent_tracker_runtime.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions
from tracker_test_support import locked_state_stub

ROOT = Path(__file__).resolve().parent.parent


TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


class _TtyStdin:
    """Small stdin stub for tests that exercise TTY-only command branches."""

    def isatty(self) -> bool:
        """Return True so tracker command handlers take their interactive path."""
        return True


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


def _patch_qr_direct_launch(monkeypatch, tracker, state, launched):
    """Wire a no-slot-contention direct qwen launch for resume-picker tests."""

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "env": env, "command": command}
        ),
    )


def _write_lmstudio_selection(home, selected):
    """Persist a selected-model state file and a minimal profile catalog under HOME.

    Parameters: home - isolated home Path; selected - profile id to write.
    Returns: None.
    """
    print(f"home={home} selected={selected}")
    state_file = home / ".config" / "lm-studio" / "selected-model"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(selected + "\n", encoding="utf-8")
    catalog = home / ".config" / "lmstudio-local-agents" / "configs" / "lmstudio" / "model-profiles.json"
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(
        json.dumps({
            "profiles": [
                {"id": "qwen4-35b-a3b", "command": "qwen4-35b-a3b", "model_key": "qwen4-35b-a3b"},
                {"id": "vibethinker", "command": "vibethinker", "model_key": "vibethinker-1.5b"},
            ]
        }),
        encoding="utf-8",
    )
    print(None)


def _capture_agent_tts(monkeypatch, tracker):
    """Patch the engine delegators to capture calls and report it as installed."""
    calls = []
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(
        tracker, "run_agent_tts", lambda args, **kwargs: calls.append(("run", args, kwargs)) or 0
    )
    monkeypatch.setattr(
        tracker, "spawn_agent_tts", lambda args: calls.append(("spawn", args, {}))
    )
    return calls


def _silent_args(action=None, voice="af_sky", codex_home="/tmp"):
    """Build a Namespace for cmd_silent matching the registered subparser."""
    return argparse.Namespace(action=action, voice=voice, codex_home=codex_home)
