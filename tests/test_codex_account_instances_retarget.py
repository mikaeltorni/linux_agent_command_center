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
from codex_account_tools import INSTANCE_ENV, create_instance, run_instance_command, selected_instance_id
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


@pytest.mark.parametrize("new_route", [None, "4", "switched"])
def test_failed_retarget_restores_only_owned_fields(isolated_home, new_route):
    """Keep tracker changes made during a failed account reload.

    Parameters: isolated_home - private login and registry; new_route - newer route, later account switch, or None.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} new_route={new_route}")
    from tracker_sessions import patch_sessions

    create_instance(open_login=False)
    transcript = isolated_home / ".codex/sessions/rollout-thread-1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text('{"type":"session_meta"}\n')
    entry = record_session(
        kind="codex", project_path="/repo", project_name="repo", summary="old",
        tmux_name="acc-old", runtime_session_id="thread-1",
        launch_env={"CODEX_HOME": str(isolated_home / ".codex"), INSTANCE_ENV: "1"},
    )
    patch_sessions([{"id": entry["id"], "set": {"codex_failover_target": "3"}}])

    def fail_reload(session_id):
        """Publish a concurrent change after switching and fail to reopen the pane.

        Parameters: session_id - switched bookmark.
        Returns: False.
        """
        print(f"session_id={session_id}")
        env = get_session(session_id)["launch_env"]
        fields = {"summary": "new", "launch_env": {**env, "ACC_LABEL": "fresh"}}
        if new_route == "switched":
            fields["launch_env"].update({INSTANCE_ENV: "5", "CODEX_HOME": "/account5"})
        elif new_route:
            fields["cli_failover_target"] = new_route
        patch_sessions([{"id": session_id, "set": fields}])
        print(False)
        return False

    assert run_instance_command(["retarget", "2", "--session", entry["id"]], reload_session_fn=fail_reload) == 2
    stored = get_session(entry["id"])
    expected_env = {**entry["launch_env"], "ACC_LABEL": "fresh"}
    if new_route == "switched":
        expected_env.update({INSTANCE_ENV: "5", "CODEX_HOME": "/account5"})
    assert stored["launch_env"] == expected_env
    assert stored["runtime_session_id"] == "thread-1"
    assert stored["summary"] == "new"
    assert stored.get("cli_failover_target") == ("4" if new_route == "4" else None)
    assert stored.get("codex_failover_target") == (None if new_route else "3")
    print(None)
