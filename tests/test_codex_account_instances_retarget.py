"""test_codex_account_instances checks: retarget scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_retarget_rewrites_session_home_and_reloads(isolated_home, capsys):
    """``retarget N --session`` changes only that session, not plain ``ca``."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    transcript = isolated_home / ".codex/sessions/2026/09/05/rollout-thread-from-account-1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text('{"type":"session_meta"}\n')
    entry = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="old login",
        tmux_name="acc-codex-old",
        launch_env={
            "CODEX_HOME": str(isolated_home / ".codex"),
            INSTANCE_ENV: "1",
        },
        runtime_session_id="thread-from-account-1",
    )
    reloads: list[str] = []
    rc = run_instance_command(
        ["retarget", "2", "--session", entry["id"]],
        reload_session_fn=lambda sid: reloads.append(sid) or True,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert reloads == [entry["id"]]
    assert selected_instance_id() == 1
    stored = get_session(entry["id"])
    assert stored is not None
    assert stored["launch_env"]["CODEX_HOME"] == created["home"]
    assert stored["launch_env"][INSTANCE_ENV] == "2"
    assert stored["runtime_session_id"] == "thread-from-account-1"
    linked = Path(created["home"]) / "sessions/2026/09/05" / transcript.name
    assert linked.samefile(transcript)
    assert not linked.is_symlink()
    assert "retargeted Codex instance 2" in out
    with linked.open("a") as stream:
        stream.write('{"type":"response_item"}\n')
    assert run_instance_command(
        ["retarget", "1", "--session", entry["id"], "--no-reload"]
    ) == 0
    assert get_session(entry["id"])["runtime_session_id"] == "thread-from-account-1"
    assert "response_item" in transcript.read_text()


def test_retarget_by_tmux_name_without_reload(isolated_home):
    """``--tmux`` finds the wrapped pane; ``--no-reload`` skips kill/resume."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    transcript = isolated_home / ".codex/sessions/rollout-old-thread.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text('{"type":"session_meta"}\n')
    record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="focused",
        tmux_name="acc-codex-focus",
        launch_env={"CODEX_HOME": str(isolated_home / ".codex"), INSTANCE_ENV: "1"},
        runtime_session_id="old-thread",
    )
    reloads: list[str] = []
    rc = run_instance_command(
        ["retarget", "2", "--tmux", "acc-codex-focus", "--no-reload"],
        reload_session_fn=lambda sid: reloads.append(sid) or True,
    )
    assert rc == 0
    assert reloads == []
    stored = get_session_by_tmux_name("acc-codex-focus")
    assert stored is not None
    assert stored["launch_env"]["CODEX_HOME"] == created["home"]
    assert selected_instance_id() == 1


def test_retarget_without_session_rejects_global_selection(isolated_home, capsys):
    """Retargeting without a pane cannot replace the ``caN`` selection path."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    rc = run_instance_command(["retarget", "2"])
    err = capsys.readouterr().err
    assert rc == 2
    assert "requires --tmux or --session" in err
    assert selected_instance_id() == 1


def test_retarget_unknown_tmux_fails(isolated_home, capsys):
    """A missing focused pane must not silently look like a global select."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    rc = run_instance_command(
        ["retarget", "2", "--tmux", "acc-missing"],
        reload_session_fn=lambda _sid: True,
    )
    err = capsys.readouterr().err
    assert rc == 2
    assert "no wrapped session" in err
    assert selected_instance_id() == 1
