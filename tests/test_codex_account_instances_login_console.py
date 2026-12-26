"""test_codex_account_instances checks: login_console scenarios (split from tests/test_codex_account_instances.py)."""

from __future__ import annotations
import base64
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
import pytest
from codex_account_tools import create_instance, list_instances, run_instance_command
from tracker_sessions import get_session, get_session_by_tmux_name, record_session

from test_codex_account_instances_common import (
    ROOT,
    SCRIPTS,
    _fake_jwt,
    _fake_login,
    _login_terminal,
    _fake_spawn_recorder,
    _install_codex_account_launchers,
    _seed_state_agents,
    isolated_home,
    load_tracker,
)


def test_instance_login_opens_one_console_per_account(isolated_home, capsys):
    """``acc ca instance login N`` opens one console; a repeat reuses it.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    spawned: list[dict] = []
    launcher = _fake_spawn_recorder(spawned)
    capsys.readouterr()

    assert run_instance_command(["login", "3"], spawn_terminal=launcher) == 0
    first_out = capsys.readouterr().out
    assert len(spawned) == 1
    assert "acc-codex-login 3" in spawned[0]["command"]
    assert spawned[0]["title"] == "Codex login [3]"
    assert spawned[0]["kind"] == "codex"
    assert spawned[0]["close_on_child_exit"] is True
    assert "opened Codex login console for instance 3" in first_out

    assert run_instance_command(["login", "3"], spawn_terminal=launcher) == 0
    second_out = capsys.readouterr().out
    assert len(spawned) == 1, "a second request must not open another console"
    assert "already open" in second_out

    assert run_instance_command(["login", "2"], spawn_terminal=launcher) == 0
    assert [entry["title"] for entry in spawned] == ["Codex login [3]", "Codex login [2]"]
    print(None)


def test_instance_login_rejects_bad_operands(isolated_home, capsys):
    """``login`` needs exactly one registered integer id and opens nothing otherwise.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    spawned: list[dict] = []
    launcher = _fake_spawn_recorder(spawned)
    for argv, message in (
        (["login"], "instance_id"),
        (["login", "2", "3"], "unrecognized arguments"),
        (["login", "two"], "instance id must be an integer"),
        (["login", "9"], "unknown Codex instance 9"),
    ):
        capsys.readouterr()
        assert run_instance_command(argv, spawn_terminal=launcher) == 2, argv
        assert message in capsys.readouterr().err, argv
        assert spawned == [], argv
        assert [row["id"] for row in list_instances()] == [1, 2], argv
    print(None)


def test_instance_login_reports_terminal_failure(isolated_home, capsys):
    """A terminal that fails to open is an error and is not treated as open.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    assert run_instance_command(["login", "2"], spawn_terminal=lambda *_a, **_k: 1) == 2
    assert "could not open a login console" in capsys.readouterr().err
    spawned: list[dict] = []
    assert run_instance_command(["login", "2"], spawn_terminal=_fake_spawn_recorder(spawned)) == 0
    assert len(spawned) == 1, "a failed launch must not block the next request"
    print(None)


def test_login_console_signs_in_only_after_enter(isolated_home):
    """Enter starts ``codex login`` with the account's own home; a failed login can be tried again.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    home = create_instance(label="Work")["home"]
    env = _fake_login(isolated_home, [1, 0])
    out, err = _login_terminal(env, "2").communicate("\n\n", timeout=20)
    assert "Codex account 2 (Work) needs ChatGPT sign-in." in out, err
    assert "Sign-in did not finish (codex login exited 1)." in out and "is signed in" in out
    calls = (isolated_home / "calls").read_text().splitlines()
    assert calls == [f"start login {home} 2 1 1 1", f"end {home}"] * 2
    print(None)


@pytest.mark.parametrize("arguments, code, message", [
    (["2"], 1, "nothing was changed"), (["7"], 2, "unknown Codex instance 7"),
    ([], 2, "usage: acc-codex-login"), (["x"], 2, "usage: acc-codex-login"), (["2", "3"], 2, "usage: acc-codex-login"),
])
def test_login_console_without_a_login(isolated_home, arguments, code, message):
    """A closed terminal, an unknown account and bad words never start ``codex login``.

    Parameters: isolated_home - temporary home; arguments - program words; code - exit status;
        message - text shown.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} arguments={arguments} code={code} message={message}")
    create_instance()
    process = _login_terminal(_fake_login(isolated_home, [0]), *arguments)
    out, err = process.communicate("", timeout=20)
    assert process.returncode == code and message in out + err
    assert not (isolated_home / "calls").exists()
    print(None)


def test_second_login_console_for_same_account_exits(isolated_home):
    """Only one terminal waits for one account, and no second window opens.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    create_instance()
    env = _fake_login(isolated_home, [])
    first = _login_terminal(env, "2")
    try:
        assert "needs ChatGPT" in first.stdout.readline()
        second = _login_terminal(env, "2")
        out, _ = second.communicate("\n", timeout=20)
        assert second.returncode == 0 and "already open" in out
        spawned: list[dict] = []
        assert run_instance_command(["login", "2"], spawn_terminal=_fake_spawn_recorder(spawned)) == 0
        assert spawned == []
    finally:
        first.communicate("", timeout=20)
    print(None)


def test_login_consoles_take_turns(isolated_home):
    """Two logins never overlap, because both use the same local port.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    homes = [create_instance()["home"], create_instance()["home"]]
    pause = 'while [ ! -e "$HOME/go" ]; do sleep 0.05; done'
    env = _fake_login(isolated_home, [0, 0], pause)
    first = _login_terminal(env, "2")
    first.stdin.write("\n")
    first.stdin.flush()
    calls = isolated_home / "calls"
    for _ in range(200):
        if calls.exists():
            break
        time.sleep(0.05)
    second = _login_terminal(env, "3")
    second.stdin.write("\n")
    second.stdin.flush()
    while "waiting for it to finish" not in second.stdout.readline():
        assert second.poll() is None
    (isolated_home / "go").touch()
    for process in (first, second):
        process.communicate(timeout=20)
        assert process.returncode == 0
    order = [(line.split()[0], line.split()[-1] if line.startswith("end") else line.split()[2]) for line in calls.read_text().splitlines()]
    assert order == [(step, home) for home in homes for step in ("start", "end")]
    print(None)
