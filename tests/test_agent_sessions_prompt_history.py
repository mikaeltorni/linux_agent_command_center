"""test_agent_sessions checks: prompt_history scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


def test_prompt_history_title_selects_only_matching_registered_session(monkeypatch):
    """The desktop bridge must never pick another session by recency."""
    tracker = load_tracker_module()
    chosen = {"id": "chosen", "summary": "Chosen", "copy_prompt": "one"}
    seen = []
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", lambda title: chosen if title == "exact title" else None)
    turns = [{"role": "user", "text": "one"}, {"role": "agent", "text": "done"}]
    monkeypatch.setattr(tracker, "discussion_for_session", lambda entry: seen.append(entry["id"]) or turns)
    monkeypatch.setattr(tracker, "show_prompt_history_popup", lambda title, prompts: seen.append((title, prompts)) or 0)

    assert tracker.cmd_prompt_history(argparse.Namespace(title="exact title", session_id="")) == 0
    assert seen == ["chosen", ("Prompt history — Chosen", turns)]
    assert tracker.cmd_prompt_history(argparse.Namespace(title="different title", session_id="")) == 2
    assert len(seen) == 2


def test_prompt_history_without_flags_uses_callers_tmux_session(monkeypatch):
    """The command typed in an ACC console must use that pane's registry row."""
    tracker = load_tracker_module()
    chosen = {"id": "caller", "summary": "Caller"}
    seen = []
    monkeypatch.setattr(tracker, "current_tmux_session_name", lambda: "acc-codex-caller")
    monkeypatch.setattr(tracker, "get_session_by_tmux_name", lambda name: chosen if name == "acc-codex-caller" else None)
    monkeypatch.setattr(tracker, "discussion_for_session", lambda entry: seen.append(entry["id"]) or [{"role": "user", "text": "hello"}])
    monkeypatch.setattr(tracker, "show_prompt_history_popup", lambda *_args: 0)

    assert tracker.cmd_prompt_history(argparse.Namespace(title="", session_id="")) == 0
    assert seen == ["caller"]


def test_prompt_history_json_emits_exact_title_scoped_prompts(monkeypatch, capsys):
    """The overlay bridge receives data without starting a second GUI."""
    tracker = load_tracker_module()
    chosen = {"id": "chosen", "summary": "Popup"}
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title",
                        lambda title: chosen if title == "exact title" else None)
    monkeypatch.setattr(tracker, "prompt_records_for_session",
                        lambda _entry: [("/goal one", []), ("further\ntext", [])])
    monkeypatch.setattr(tracker, "discussion_for_session",
                        lambda _entry: [{"role": "user", "text": "/goal one"},
                                        {"role": "agent", "text": "Done"}])
    monkeypatch.setattr(tracker, "show_prompt_history_popup",
                        lambda *_args: pytest.fail("JSON mode opened a window"))

    assert tracker.cmd_prompt_history(argparse.Namespace(
        title="exact title", session_id="", json=True)) == 0
    assert json.loads(capsys.readouterr().out) == {
        "title": "Prompt history — Popup", "prompts": ["/goal one", "further\ntext"],
        "prompt_images": [[], []],
        "turns": [{"role": "user", "text": "/goal one"},
                  {"role": "agent", "text": "Done"}]}
