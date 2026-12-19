"""test_codex_account_instances checks: launchers scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_codex_account_launchers_are_installed_for_every_instance(tmp_path):
    """The installer generates a numbered raw-CLI launcher per account slot."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)

    result = _install_codex_account_launchers(home)

    assert result.returncode == 0, result.stderr
    for instance_id in range(1, 10):
        launcher = home / ".local" / "bin" / f"codex{instance_id}"
        assert launcher.is_file()
        assert os.access(launcher, os.X_OK)


def test_codex2_pins_the_instance_for_one_raw_run(tmp_path):
    """``codex2`` exports the account for that run and execs the tracked CLI."""
    home = tmp_path / "home"
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    # Stand in for the tracked `codex` launcher: report what it inherited
    # instead of starting a real agent.
    (bin_dir / "codex").write_text(
        "#!/usr/bin/env bash\n"
        'printf "instance=%s args=%s\\n" "${ACC_CODEX_INSTANCE:-unset}" "$*"\n',
        encoding="utf-8",
    )
    (bin_dir / "codex").chmod(0o755)
    assert _install_codex_account_launchers(home).returncode == 0

    run = subprocess.run(
        [str(bin_dir / "codex2"), "resume", "--last"],
        env={**os.environ, "HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
    )

    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "instance=2 args=resume --last"


def test_codexn_does_not_persist_the_selection(isolated_home, tmp_path, monkeypatch):
    """Only ``caN``/``catN`` change the default; ``codexN`` overrides one run."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    assert selected_instance_id() == 1
    # codexN only exports the env var the shared resolver already honors.
    monkeypatch.setenv(INSTANCE_ENV, "2")
    assert resolve_selected_instance()["id"] == 2
    assert selected_instance_id() == 1


def test_codex_account_launcher_reports_a_missing_wrapper(tmp_path):
    """Without the tracked `codex` launcher, `codexN` fails loudly, not silently."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    assert _install_codex_account_launchers(home).returncode == 0

    run = subprocess.run(
        [str(home / ".local" / "bin" / "codex3")],
        env={**os.environ, "HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
    )

    assert run.returncode == 127
    assert "codex" in run.stderr


def test_priority_command_and_cx_launch(isolated_home, monkeypatch, capsys):
    """Persist, query and clear priority separately from the saved launch default.

    Parameters: isolated_home - test account home; monkeypatch - pytest patch fixture;
        capsys - captured command output.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} monkeypatch={monkeypatch} capsys={capsys}")
    tracker = load_tracker()
    create_instance(open_login=False)
    assert tracker.cmd_launch_codex(tracker.parse_args(["cx", "instance", "priority", "2"])) == 0
    assert tracker.cmd_launch_codex(tracker.parse_args(["ca", "instance", "priority", "9"])) == 2
    assert tracker.cmd_launch_codex(tracker.parse_args(["ca", "instance", "priority", "bad"])) == 2
    assert tracker.cmd_launch_codex(tracker.parse_args(["ca", "instance", "priority"])) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "2"
    assert selected_instance_id() == 1
    import codex_failover

    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": account, "available": True, "authenticated": True, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": deadline},
        ]}
        for account, deadline in [(1, 2000), (2, 2300)]
    ]}}}
    monkeypatch.setattr(codex_failover, "read_status", lambda: quota)
    monkeypatch.setattr(codex_failover.time, "time", lambda: 1000)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: "/repo")
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.delenv(INSTANCE_ENV)
    accounts = []
    monkeypatch.setattr(tracker, "launch_agent", lambda *a, **k: accounts.append(
        resolve_selected_instance()["id"]
    ) or 0)
    for command in ["cx", "ca", "cx1", "cx"]:
        assert tracker.cmd_launch_codex(tracker.parse_args([command, "hello"])) == 0
    assert accounts == [2, 1, 1, 1]
    monkeypatch.delenv(INSTANCE_ENV)
    quota["clis"]["codex"]["instances"][1]["windows"][0]["used_percent"] = 100
    assert tracker.cmd_launch_codex(tracker.parse_args(["cx", "hello"])) == 0
    select_instance(2)
    assert tracker.cmd_launch_codex(tracker.parse_args(["cx", "hello"])) == 0
    assert accounts[-1] == 1
    assert tracker.cmd_launch_codex(tracker.parse_args(["cx", "instance", "priority", "clear"])) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "0"
    print(None)
