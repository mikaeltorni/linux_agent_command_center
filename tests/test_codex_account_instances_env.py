"""test_codex_account_instances checks: env scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_resolve_selected_instance_uses_env(isolated_home, monkeypatch):
    """ACC_CODEX_INSTANCE selects the matching isolated home."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    monkeypatch.setenv(INSTANCE_ENV, "2")
    selected = resolve_selected_instance()
    assert selected["id"] == 2
    assert selected["home"] == created["home"]
    assert selected_codex_home() == created["home"]


def test_resolve_rejects_unknown_instance(isolated_home, monkeypatch):
    """An unknown ACC_CODEX_INSTANCE fails before any Codex process starts."""
    list_instances()
    monkeypatch.setenv(INSTANCE_ENV, "9")
    with pytest.raises(CodexInstanceError, match="unknown Codex instance 9"):
        resolve_selected_instance()


def test_launch_env_uses_selected_codex_home(isolated_home, monkeypatch):
    """``ACC_CODEX_INSTANCE=2`` copies that home into the persistent launch env."""
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    monkeypatch.setenv(INSTANCE_ENV, "2")
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == created["home"]
    assert env[INSTANCE_ENV] == "2"


def test_launch_env_default_stays_primary(isolated_home):
    """Unset ACC_CODEX_INSTANCE keeps Codex on ~/.codex."""
    tracker = load_tracker()
    list_instances()
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == str(isolated_home / ".codex")
    assert env[INSTANCE_ENV] == "1"


def test_unknown_instance_env_fails_metadata(isolated_home, monkeypatch):
    """Launch metadata refuses a missing instance instead of falling back."""
    tracker = load_tracker()
    list_instances()
    monkeypatch.setenv(INSTANCE_ENV, "4")
    with pytest.raises(tracker.CodexInstanceError, match="unknown Codex instance 4"):
        tracker.agent_metadata_env("codex", "/repo", "repo", 1)


def test_help_documents_instance_env_and_commands():
    """``acc help`` must mention the instance commands and selector env var."""
    tracker = load_tracker()
    import acc_help

    text = acc_help.render_reference(tracker._build_parser(), tracker.AGENT_TYPES)
    assert "ACC_CODEX_INSTANCE" in text
    assert "ca instance" in text
    assert "acc ca instance login N" in text
    assert "ca2" in text
    # The launch-free login switch is documented next to the launch commands.
    assert "cat2" in text
