"""test_codex_account_instances checks: state_agents scenarios (split from tests/test_codex_account_instances.py)."""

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
from codex_account_tools import create_instance
from tracker_sessions import get_session, get_session_by_tmux_name, record_session

from test_codex_account_instances_common import (
    ROOT,
    SCRIPTS,
    _fake_jwt,
    _fake_spawn_recorder,
    _install_codex_account_launchers,
    _seed_state_agents,
    isolated_home,
    load_tracker,
)


def test_remove_clears_state_agent_bindings(isolated_home):
    """Remove also clears codex_home/codex_instance in state.json agent records, keeping window numbers.

    Parameters: isolated_home - private account and tracker directory.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    state_path = _seed_state_agents(
        Path(os.environ["ACC_TRACKER_STATE_DIR"]), 2, str(created["home"])
    )
    assert tracker.main(["ca", "instance", "remove", "2"]) == 0
    state = json.loads(state_path.read_text(encoding="utf-8"))
    agents = state["agents"]
    assert state["retired_end_hook_agents"] == agents
    assert "codex_home" not in agents["codex-a"]
    assert "codex_instance" not in agents["codex-a"]
    assert agents["codex-a"]["instance_number"] == 1
    assert "codex_home" not in agents["codex-b"]
    assert "codex_instance" not in agents["codex-b"]
    assert agents["vibe-w"]["instance_number"] == 4
    print(None)


def test_move_rewrites_state_agent_bindings(isolated_home):
    """Move rewrites state.json agent bindings, preserving value types and window numbers.

    Parameters: isolated_home - private account and tracker directory.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    third = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    state_path = _seed_state_agents(
        Path(os.environ["ACC_TRACKER_STATE_DIR"]), 4, str(third["home"])
    )
    assert tracker.main(["ca", "instance", "remove", "3"]) == 0
    assert tracker.main(["ca", "instance", "move", "4", "3"]) == 0
    state = json.loads(state_path.read_text(encoding="utf-8"))
    agents = state["agents"]
    assert state["retired_end_hook_agents"] == agents
    assert agents["codex-a"]["codex_home"] == str(isolated_home / ".codex-account-3")
    assert agents["codex-a"]["codex_instance"] == 3
    assert agents["codex-a"]["instance_number"] == 1
    assert agents["codex-b"]["codex_instance"] == "3"
    assert agents["vibe-w"]["instance_number"] == 4
    print(None)
