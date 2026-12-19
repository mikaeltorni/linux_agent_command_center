"""test_codex_account_instances checks: rate_limit scenarios (split from tests/test_codex_account_instances.py)."""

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


@pytest.mark.parametrize("command, instance_id", [("ca", "1"), ("ca1", "1"), ("ca2", "2")])
def test_bare_codex_launch_defers_model_to_account_rate_limit(
    isolated_home, monkeypatch, command, instance_id
):
    """Bare Codex launches defer model selection while keeping high effort.

    Parameters: isolated_home - isolated account home; monkeypatch - pytest fixture; command - launcher name; instance_id - selected Codex account id.
    Returns: None.
    """
    print(
        f"isolated_home={isolated_home} monkeypatch={monkeypatch} command={command} instance_id={instance_id}"
    )
    tracker = load_tracker()
    if instance_id == "2":
        create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    else:
        list_instances()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    captured: dict = {}
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(
            kind=kind,
            prompt=prompt,
            model=kwargs.get("model"),
            effort=kwargs.get("reasoning_effort"),
        )
        or 0,
    )

    result = tracker.cmd_launch_codex(
        tracker.parse_args([command, "hello", "world"])
    )

    assert result == 0
    assert captured == {
        "kind": "codex",
        "prompt": "hello world",
        "model": None,
        "effort": "medium",
    }
    assert os.environ[INSTANCE_ENV] == instance_id
    print(None)
