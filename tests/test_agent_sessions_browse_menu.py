"""test_agent_sessions checks: browse_menu scenarios (split from tests/test_agent_sessions.py)."""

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


def test_sessions_list_plain_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/seed/repo",
        project_name="repo",
        summary="Seed summary label",
        tmux_name="acc-grok-seed0001",
        session_id="seed0001",
        root=tmp_path,
    )
    env = os.environ.copy()
    env["ACC_TRACKER_STATE_DIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(TRACKER_PATH), "sessions", "list", "--plain"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0
    assert "Seed summary label" in result.stdout
    assert "/seed/repo" in result.stdout
    assert "2026" in result.stdout


def test_browse_uses_zenity_overlay_without_tty(monkeypatch, tmp_path):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DISPLAY", ":0")
    rows = [
        {
            "id": "sess1",
            "summary": "Overlay task",
            "project_path": "/proj",
            "project_name": "proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "codex",
            "tmux_name": "acc-codex-sess1",
        }
    ]
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "pick_session_zenity", lambda _rows: "sess1")
    attached: list[str] = []
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, root=None: attached.append(session_id) or 0,
    )
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: False)

    assert tracker_sessions.browse_sessions_interactive(rows) == 0
    assert attached == ["sess1"]


def test_terminal_browser_transfers_highlighted_session(monkeypatch, capsys):
    """Pressing t hands the highlighted ACC row to the transfer callback."""
    rows = [
        {
            "id": "sess1",
            "summary": "Source task",
            "project_path": "/proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "claude",
            "tmux_name": "acc-claude-sess1",
        }
    ]
    keys = iter(["t"])
    transferred: list[str] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    assert tracker_sessions.browse_sessions_interactive(
        rows,
        transfer_fn=lambda session_id: transferred.append(session_id) or 0,
    ) == 0
    assert transferred == ["sess1"]
    assert "t transfer" in capsys.readouterr().out


def test_transfer_agent_menu_types_prompt_and_uses_only_vertical_selection(
    monkeypatch, capsys
):
    """Up/Down pick a harness while Left/Right edit the free-text prompt."""
    keys = iter(["a", "b", "\x1b[D", "x", "2", "\x1b[B", "\x1b[D", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        )
        or 0,
    )

    assert result == 0
    assert launched == [("source-id", "cca", "ax2b", None, None, None)]
    rendered = capsys.readouterr().out
    assert "Up/Down agent" in rendered
    assert "Left/Right edit" in rendered


def test_transfer_agent_menu_selects_registered_codex_instance(monkeypatch, capsys):
    """Codex transfers add a vertical CX stage without stealing prompt input."""
    keys = iter(["n", "\n", "\x1b[B", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[
            ("CX1 — primary", 1, True),
            ("CX2 — work", 2, False),
        ],
    )

    assert result == 0
    assert launched == [("source-id", "ca", "xn", 2, None, None)]
    rendered = capsys.readouterr().out
    assert "Choose Codex account" in rendered
    assert "CX1 — primary" in rendered
    assert "CX2 — work" in rendered


def test_transfer_agent_menu_selects_model_after_codex_instance(monkeypatch, capsys):
    """The receiver model is a vertical stage after the optional CX stage."""
    keys = iter(["\n", "\n", "\x1b[B", "q", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[("CX1 — primary", 1, True)],
        models_by_harness={
            "ca": [
                ("GPT-6 Astra", "gpt-6-astra", True),
                ("GPT-5.5", "gpt-5.5", False),
            ]
        },
    )

    assert result == 0
    assert launched == [
        ("source-id", "ca", "xq", 1, "gpt-5.5", None)
    ]
    rendered = capsys.readouterr().out
    assert "Choose receiver model" in rendered
    assert "GPT-6 Astra" in rendered
    assert "GPT-5.5" in rendered


def test_transfer_agent_menu_selects_reasoning_after_model(monkeypatch, capsys):
    """Reasoning is selected vertically while typing still edits the prompt."""
    keys = iter(["\n", "\n", "\n", "\x1b[B", "r", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[("CX1 — primary", 1, True)],
        models_by_harness={
            "ca": [("GPT-6 Astra", "gpt-6-astra", True)]
        },
        efforts_for_selection=lambda harness, model: [
            ("High", "high", True),
            ("Max", "max", False),
            ("Ultra", "ultra", False),
        ],
    )

    assert result == 0
    assert launched == [
        ("source-id", "ca", "xr", 1, "gpt-6-astra", "max")
    ]
    rendered = capsys.readouterr().out
    assert "Choose reasoning effort" in rendered
    assert "High" in rendered
    assert "Max" in rendered
    assert "Ultra" in rendered


def test_transfer_agent_menu_escape_cancels(monkeypatch):
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: "\x1b")
    assert tracker_sessions.select_transfer_agent_interactive(
        "source-id", [("Codex", "ca")], lambda *_args: 99
    ) == 0


def test_transfer_backtracks_without_losing_unicode_prompt_or_model_effort(monkeypatch):
    """Keep edits and per-model reasoning choices across backward navigation.

    Parameters: monkeypatch - substitute the terminal and key stream.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    keys = iter([
        "🐍", "ä", "\x1b[D", "\x7f", "語", "\x1b[C", "!",
        "\n", "\n", "\n", "\x1b[A", "\x1b", "\x1b[B", "\n", "\x1b",
        "\x1b[A", "\x1b", "\x1b", "\n", "\n", "\n", "\n",
    ])
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))
    launches = []
    status = tracker_sessions.select_transfer_agent_interactive(
        "source", [("Codex", "ca")], lambda *args: launches.append(args) or 7,
        codex_instances=[("Account", 3, True)],
        models_by_harness={"ca": [("A", "a", True), ("B", "b", False)]},
        efforts_for_selection=lambda harness, model: [
            ("Low", "low", True), ("High", "high", False),
        ],
    )
    assert status == 7
    assert launches == [("source", "ca", "語ä!", 3, "a", "high")]
    print(None)
