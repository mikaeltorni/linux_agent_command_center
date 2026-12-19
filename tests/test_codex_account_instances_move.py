"""test_codex_account_instances checks: move scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_remove_selected_extra_falls_back_to_primary(isolated_home, monkeypatch):
    """Removing the selected extra instance returns later launches to id 1."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    select_instance(2)
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    remove_instance(2)
    assert selected_instance_id() == 1
    assert resolve_selected_instance()["id"] == 1


def test_remove_clears_session_bindings_and_login_files(isolated_home):
    """Removing an instance also clears its session bindings and login files."""
    from tracker_sessions import locked_registry

    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    home = Path(created["home"])
    entry = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="bound",
        tmux_name="acc-codex-rm",
        launch_env={"CODEX_HOME": str(home), INSTANCE_ENV: "2"},
    )
    other = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="unbound",
        tmux_name="acc-codex-keep",
        launch_env={"CODEX_HOME": str(isolated_home / ".codex"), INSTANCE_ENV: "1"},
    )
    with locked_registry() as data:
        row = data["sessions"][entry["id"]]
        row["codex_failover_target"] = "2"
        row["cli_failover_target"] = "CX2"
    login_dir = Path(os.environ["CODEX_AGENT_TRACKER_STATE_DIR"]) / "codex-login"
    login_dir.mkdir(parents=True, exist_ok=True)
    lock = login_dir / "instance-2.lock"
    marker = login_dir / "instance-2.opening"
    lock.touch()
    marker.touch()
    removed = remove_instance(2)
    assert removed["id"] == 2
    assert not home.exists()
    stored = get_session(entry["id"])
    assert stored is not None
    assert stored["launch_env"] == {}
    assert "codex_failover_target" not in stored
    assert "cli_failover_target" not in stored
    untouched = get_session(other["id"])
    assert untouched["launch_env"][INSTANCE_ENV] == "1"
    assert untouched["launch_env"]["CODEX_HOME"] == str(isolated_home / ".codex")
    assert not lock.exists()
    assert not marker.exists()
    print(None)


def test_remove_keep_home_still_clears_bindings(isolated_home):
    """``keep_home`` preserves the directory, but the id bindings are still cleared."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    home = Path(created["home"])
    entry = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="bound",
        tmux_name="acc-codex-kh",
        launch_env={"CODEX_HOME": str(home), INSTANCE_ENV: "2"},
    )
    remove_instance(2, keep_home=True)
    assert home.is_dir()
    assert get_session(entry["id"])["launch_env"] == {}
    print(None)


def test_remove_clears_priority_of_removed_instance(isolated_home):
    """A CX priority pointing at the removed account is reset to zero."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    configure_codex_priority(2)
    assert preferred_codex_instance() == 2
    remove_instance(2)
    assert preferred_codex_instance() == 0
    print(None)


def test_move_renumbers_instance_everywhere(isolated_home):
    """``move FROM TO`` renumbers the registry row, home, selection, priority, sessions, and login files."""
    from tracker_sessions import locked_registry

    first = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    third = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    select_instance(4)
    configure_codex_priority(4)
    home4 = Path(third["home"])
    entry = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="bound",
        tmux_name="acc-codex-mv",
        launch_env={"CODEX_HOME": str(home4), INSTANCE_ENV: "4"},
    )
    other = record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="unbound",
        tmux_name="acc-codex-mv2",
        launch_env={"CODEX_HOME": str(first["home"]), INSTANCE_ENV: "2"},
    )
    with locked_registry() as data:
        row = data["sessions"][entry["id"]]
        row["codex_failover_target"] = "4"
        row["cli_failover_target"] = "CX4"
    login_dir = Path(os.environ["CODEX_AGENT_TRACKER_STATE_DIR"]) / "codex-login"
    login_dir.mkdir(parents=True, exist_ok=True)
    lock4 = login_dir / "instance-4.lock"
    lock4.touch()
    remove_instance(3)
    moved = move_instance(4, 3)
    assert moved["id"] == 3
    assert moved["home"] == str(isolated_home / ".codex-account-3")
    assert [row["id"] for row in list_instances()] == [1, 2, 3]
    assert not home4.exists()
    assert (isolated_home / ".codex-account-3").is_dir()
    assert selected_instance_id() == 3
    assert preferred_codex_instance() == 3
    stored = get_session(entry["id"])
    assert stored["launch_env"]["CODEX_HOME"] == str(isolated_home / ".codex-account-3")
    assert stored["launch_env"][INSTANCE_ENV] == "3"
    assert stored["codex_failover_target"] == "3"
    assert stored["cli_failover_target"] == "CX3"
    untouched = get_session(other["id"])
    assert untouched["launch_env"][INSTANCE_ENV] == "2"
    assert untouched["launch_env"]["CODEX_HOME"] == str(first["home"])
    assert not lock4.exists()
    assert (login_dir / "instance-3.lock").exists()
    assert resolve_instance(3)["home"] == moved["home"]
    print(None)


def test_move_rejects_primary_unknown_occupied_and_existing_home(isolated_home):
    """Move refuses the primary id, unknown source, occupied target, and an existing destination home."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    with pytest.raises(CodexInstanceError, match="cannot move the primary"):
        move_instance(1, 4)
    with pytest.raises(CodexInstanceError, match="cannot move onto the primary"):
        move_instance(2, 1)
    with pytest.raises(CodexInstanceError, match="unknown Codex instance 9"):
        move_instance(9, 4)
    with pytest.raises(CodexInstanceError, match="already exists"):
        move_instance(2, 3)
    (isolated_home / ".codex-account-4").mkdir()
    with pytest.raises(CodexInstanceError, match="destination home already exists"):
        move_instance(2, 4)
    assert [row["id"] for row in list_instances()] == [1, 2, 3]
    print(None)


def test_move_via_instance_command(isolated_home, capsys):
    """``acc ca instance move FROM TO`` exits 0 and renumbers; bad usage exits 2."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    remove_instance(3)
    rc = run_instance_command(["move", "4", "3"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "moved Codex instance 4 to 3" in out
    assert [row["id"] for row in list_instances()] == [1, 2, 3]
    assert run_instance_command(["move", "4", "2"]) == 2
    assert run_instance_command(["move", "2"]) == 2
    print(None)


def test_instance_move_keeps_native_rollouts_resumable(isolated_home):
    """Keep live and archived Codex conversations indexed at their moved files.

    Parameters: isolated_home - temporary home and ACC registry.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    for _ in range(3):
        create_instance(open_login=False)
    home4 = Path(resolve_instance(4)["home"])
    home3 = Path(remove_instance(3)["home"])
    live = Path("sessions/2026/12/07/rollout-live.jsonl")
    archived = Path("archived_sessions/rollout-archived.jsonl")
    foreign = isolated_home / ".codex-account-40" / live
    for path in (home4 / live, home4 / archived, foreign):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{path.name}\n")
    with closing(sqlite3.connect(home4 / "state_5.sqlite")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT NOT NULL, archived INTEGER)")
        db.executemany("INSERT INTO threads VALUES (?, ?, ?)", [
            ("live", str(home4 / live), 0),
            ("archived", str(home4 / archived), 1),
            ("foreign", str(foreign), 0),
        ])

    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "codex-agent-tracker"), "ca", "instance", "move", "4", "3"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    assert not home4.exists()
    with closing(sqlite3.connect((home3 / "state_5.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        indexed = db.execute("SELECT id, rollout_path, archived FROM threads ORDER BY id").fetchall()
    assert indexed == [
        ("archived", str(home3 / archived), 1),
        ("foreign", str(foreign), 0),
        ("live", str(home3 / live), 0),
    ]
    assert all(Path(path).read_text() == f"{Path(path).name}\n" for _, path, _ in indexed)
    print(None)


def test_instance_move_preserves_account_on_native_index_error(isolated_home):
    """Reject a move when the native index cannot be read.

    Parameters: isolated_home - temporary home and ACC registry.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    home2 = Path(create_instance(open_login=False)["home"])
    select_instance(2)
    configure_codex_priority(2)
    damaged = b"invalid SQLite database"
    (home2 / "state_5.sqlite").write_bytes(damaged)

    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "codex-agent-tracker"), "ca", "instance", "move", "2", "3"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 2, result.stdout[-3000:]
    assert "Codex thread index" in result.stderr
    assert (home2 / "state_5.sqlite").read_bytes() == damaged
    assert not (isolated_home / ".codex-account-3").exists()
    assert [row["id"] for row in list_instances()] == [1, 2]
    assert selected_instance_id() == preferred_codex_instance() == 2
    print(None)
