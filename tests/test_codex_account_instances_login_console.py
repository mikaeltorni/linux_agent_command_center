"""test_codex_account_instances checks: login_console scenarios (split from tests/test_codex_account_instances.py)."""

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
    assert "login-console 3" in spawned[0]["command"]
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


def test_login_console_waits_for_enter_before_codex_login(isolated_home):
    """No ``codex login`` (and so no browser) starts until Enter is pressed.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    script = _ConsoleScript(keys=[""], results=[0])
    status = run_login_console(
        2, read_line=script.read_line, run_login=script.run_login, sleep=lambda _s: None
    )
    assert status == 0
    assert script.events == ["enter-prompt", "codex-login"]
    env = script.envs[0]
    assert env["CODEX_HOME"] == created["home"]
    assert env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert env["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert env["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
    print(None)


def test_login_console_closed_before_enter_never_logs_in(isolated_home):
    """Closing the console before Enter leaves the account untouched.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    script = _ConsoleScript(keys=[None], results=[])
    status = run_login_console(
        2, read_line=script.read_line, run_login=script.run_login, sleep=lambda _s: None
    )
    assert status == 1
    assert script.events == ["enter-prompt"]
    assert not (isolated_home / ".codex-account-2" / "auth.json").exists()
    print(None)


def test_login_console_retries_after_failed_login(isolated_home, capsys):
    """A failed sign-in offers Enter again instead of closing the console.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    script = _ConsoleScript(keys=["", ""], results=[1, 0])
    status = run_login_console(
        2, read_line=script.read_line, run_login=script.run_login, sleep=lambda _s: None
    )
    assert status == 0
    assert script.events == ["enter-prompt", "codex-login", "enter-prompt", "codex-login"]
    assert "did not finish" in capsys.readouterr().out
    print(None)


def test_login_console_rejects_unknown_instance(isolated_home, capsys):
    """An unknown id fails before any prompt or login.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    script = _ConsoleScript(keys=[""], results=[0])
    status = run_login_console(
        7, read_line=script.read_line, run_login=script.run_login, sleep=lambda _s: None
    )
    assert status == 2
    assert script.events == []
    assert "unknown Codex instance 7" in capsys.readouterr().err
    print(None)


def test_second_login_console_for_same_account_exits(isolated_home, capsys):
    """While one console owns an account, another for it exits immediately.

    Parameters: isolated_home - temporary home and tracker state; capsys -
        pytest output capture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} capsys={capsys}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    started = threading.Event()
    release = threading.Event()

    def held_read_line(prompt: str = "") -> str:
        """Keep the first console waiting at its Enter prompt.

        Parameters: prompt - prompt text shown to the user.
        Returns: an empty line once released.
        """
        print(f"prompt={prompt!r}")
        started.set()
        release.wait(5)
        print("")
        return ""

    first = threading.Thread(
        target=run_login_console,
        args=(2,),
        kwargs={
            "read_line": held_read_line,
            "run_login": lambda _env: 0,
            "sleep": lambda _s: None,
        },
    )
    first.start()
    assert started.wait(5)
    script = _ConsoleScript(keys=[""], results=[0])
    try:
        status = run_login_console(
            2, read_line=script.read_line, run_login=script.run_login, sleep=lambda _s: None
        )
        assert status == 0
        assert script.events == []
        assert "already open" in capsys.readouterr().out
        spawned: list[dict] = []
        assert run_instance_command(["login", "2"], spawn_terminal=_fake_spawn_recorder(spawned)) == 0
        assert spawned == [], "an open console must not get a duplicate window"
    finally:
        release.set()
        first.join(5)
    print(None)


def test_login_consoles_take_turns_on_the_localhost_callback(isolated_home):
    """Two accounts never run ``codex login`` at the same time.

    Both would bind the same localhost callback port, so the second waits
    until the first finishes.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    in_login = threading.Event()
    finish_login = threading.Event()
    order: list[str] = []

    def slow_login(env: dict) -> int:
        """Hold the callback until released.

        Parameters: env - environment the login runs with.
        Returns: 0, a successful login.
        """
        print(f"env_home={env.get('CODEX_HOME')}")
        order.append("2-start")
        in_login.set()
        finish_login.wait(5)
        order.append("2-end")
        print(0)
        return 0

    def quick_login(env: dict) -> int:
        """Record the second account's login.

        Parameters: env - environment the login runs with.
        Returns: 0, a successful login.
        """
        print(f"env_home={env.get('CODEX_HOME')}")
        order.append("3-start")
        print(0)
        return 0

    first = threading.Thread(
        target=run_login_console,
        args=(2,),
        kwargs={"read_line": lambda _p="": "", "run_login": slow_login, "sleep": lambda _s: None},
    )
    first.start()
    assert in_login.wait(5)
    second = threading.Thread(
        target=run_login_console,
        args=(3,),
        kwargs={"read_line": lambda _p="": "", "run_login": quick_login, "sleep": lambda _s: None},
    )
    second.start()
    second.join(0.5)
    assert order == ["2-start"], "account 3 must wait for account 2's callback"
    finish_login.set()
    first.join(5)
    second.join(5)
    assert order == ["2-start", "2-end", "3-start"]
    print(None)


def test_console_entrypoint_runs_codex_login_only_after_enter(isolated_home):
    """The terminal command signs in through ``codex login`` after Enter.

    Parameters: isolated_home - temporary HOME and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    calls = isolated_home / "codex-calls.txt"

    closed = _run_console_script(isolated_home, ["login-console", "2"], stdin="")
    assert closed.returncode == 1, closed.stderr
    assert not calls.exists(), "no browser login may start before Enter"

    signed_in = _run_console_script(isolated_home, ["login-console", "2"], stdin="\n")
    assert signed_in.returncode == 0, signed_in.stderr
    assert calls.read_text(encoding="utf-8").splitlines() == [f"login {created['home']}"]
    assert "Press Enter" in signed_in.stdout
    print(None)


def test_console_entrypoint_rejects_bad_operands(isolated_home):
    """The console entrypoint needs one registered integer id.

    Parameters: isolated_home - temporary HOME and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    for argv in (
        [],
        ["unknown-action", "2"],
        ["login-console"],
        ["login-console", "x"],
        ["login-console", "2", "3"],
        ["login-console", "9"],
    ):
        completed = _run_console_script(isolated_home, argv, stdin="\n")
        assert completed.returncode == 2, (argv, completed.stdout, completed.stderr)
        assert not (isolated_home / "codex-calls.txt").exists(), argv
    print(None)
