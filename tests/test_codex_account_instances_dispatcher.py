"""test_codex_account_instances checks: dispatcher scenarios (split from tests/test_codex_account_instances.py)."""

from __future__ import annotations
import base64
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
import pytest
from codex_account_instances import INSTANCE_ENV, CodexInstanceError, configure_codex_priority, create_instance, format_instance_list, list_instances, move_instance, preferred_codex_instance, remove_instance, resolve_instance, resolve_selected_instance, run_instance_command, run_login_console, select_instance, selected_codex_home, selected_instance_id
from tracker_sessions import get_session, get_session_by_tmux_name, record_session

from test_codex_account_instances_common import (
    ROOT,
    SCRIPTS,
    _ConsoleScript,
    _fake_jwt,
    _fake_spawn_recorder,
    _install_codex_account_launchers,
    _run_console_script,
    _seed_state_agents,
    isolated_home,
    load_tracker,
)


def test_ca_instance_list_is_not_a_launch_prompt(isolated_home, monkeypatch, capsys):
    """``ca instance list`` must not be treated as a Codex prompt."""
    tracker = load_tracker()
    launched: list[dict] = []
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda *args, **kwargs: launched.append({"args": args, "kwargs": kwargs}) or 0,
    )
    args = tracker.parse_args(["ca", "instance", "list"])
    result = tracker.cmd_launch_codex(args)
    out = capsys.readouterr().out
    assert result == 0
    assert launched == []
    assert "1" in out
    assert str(isolated_home / ".codex") in out


def test_ca_instance_create_and_remove_through_dispatcher(isolated_home, monkeypatch, capsys):
    """The dispatcher reserved word ``instance`` drives create and remove."""
    tracker = load_tracker()
    spawned: list[str] = []
    monkeypatch.setattr(
        tracker,
        "_spawn_codex_instance_login",
        lambda command, **kwargs: spawned.append(command) or 0,
    )
    create_args = tracker.parse_args(["ca", "instance", "create", "--label", "trial"])
    create_result = tracker.cmd_launch_codex(create_args)
    create_out = capsys.readouterr().out
    assert create_result == 0
    assert "instance 2" in create_out
    assert spawned and "login-console 2" in spawned[0]
    assert "press Enter in the new console" in create_out
    assert (isolated_home / ".codex-account-2").is_dir()

    remove_args = tracker.parse_args(["ca", "instance", "remove", "2"])
    remove_result = tracker.cmd_launch_codex(remove_args)
    assert remove_result == 0
    assert not (isolated_home / ".codex-account-2").exists()
    assert [row["id"] for row in list_instances()] == [1]


def test_oa_instance_create_stays_a_prompt(monkeypatch):
    """OpenRouter ``oa instance create`` is a normal prompt, not account management."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt) or 0,
    )
    result = tracker.cmd_launch_codex(tracker.parse_args(["oa", "instance", "create"]))
    assert result == 0
    assert captured["kind"] == "openrouter"
    assert captured["prompt"] == "instance create"


def test_ca_hello_still_launches(monkeypatch):
    """A normal ``ca`` prompt is unchanged by the instance reserved word."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt) or 0,
    )
    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "hello", "world"]))
    assert result == 0
    assert captured["kind"] == "codex"
    assert captured["prompt"] == "hello world"
