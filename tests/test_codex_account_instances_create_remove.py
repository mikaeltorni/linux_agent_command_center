"""test_codex_account_instances checks: create_remove scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_list_seeds_primary_instance(isolated_home):
    """A first list call records the existing ~/.codex home as instance 1."""
    rows = list_instances()
    assert len(rows) == 1
    assert rows[0]["id"] == 1
    assert rows[0]["builtin"] is True
    assert rows[0]["home"] == str(isolated_home / ".codex")
    assert rows[0]["logged_in"] is False


def test_create_provisions_isolated_home_without_copying_auth(isolated_home):
    """Create seeds current config, instructions, hooks, and skills but not credentials.

    Parameters: isolated_home - temporary home with the primary Codex profile.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    primary = isolated_home / ".codex"
    primary.mkdir()
    (primary / "config.toml").write_text(
        'model = "gpt-6.1-sol"\n', encoding="utf-8"
    )
    (primary / "auth.json").write_text('{"tokens":{"access_token":"secret"}}\n', encoding="utf-8")
    (primary / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
    (primary / "hooks.json").write_text(
        '{"hooks":{"UserPromptSubmit":[]}}\n', encoding="utf-8"
    )
    skill_source = isolated_home / "prompts" / "skills" / "worktree"
    skill_source.mkdir(parents=True)
    (skill_source / "SKILL.md").write_text("# Worktree\n", encoding="utf-8")
    (primary / "skills").mkdir()
    (primary / "skills" / "worktree").symlink_to(skill_source, target_is_directory=True)
    copied_skill = primary / "skills" / "local-review"
    copied_skill.mkdir()
    (copied_skill / "SKILL.md").write_text("# Review\n", encoding="utf-8")
    system_skill = primary / "skills" / ".system" / "skill-installer"
    system_skill.mkdir(parents=True)
    (system_skill / "SKILL.md").write_text("# Managed by Codex\n", encoding="utf-8")
    spawned: list[str] = []

    created = create_instance(
        label="trial",
        open_login=False,
        spawn_terminal=lambda command, **_kwargs: spawned.append(command) or 0,
    )

    assert created["id"] == 2
    assert created["label"] == "trial"
    assert created["home"] == str(isolated_home / ".codex-account-2")
    new_home = Path(created["home"])
    assert (new_home / "config.toml").read_text(encoding="utf-8") == (
        'model = "gpt-6.1-sol"\n'
    )
    assert (new_home / "AGENTS.md").read_text(encoding="utf-8") == "# agents\n"
    assert (new_home / "hooks.json").read_text(encoding="utf-8") == (
        '{"hooks":{"UserPromptSubmit":[]}}\n'
    )
    assert (new_home / "skills" / "worktree").is_symlink()
    assert (new_home / "skills" / "worktree").resolve() == skill_source
    assert (new_home / "skills" / "local-review" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "# Review\n"
    assert not (new_home / "skills" / ".system").exists()
    assert not (new_home / "auth.json").exists()
    assert spawned == []
    ids = [row["id"] for row in list_instances()]
    assert ids == [1, 2]
    print(None)


def test_create_preserves_existing_instance_skill(isolated_home):
    """Provisioning never overwrites an existing instance-specific skill."""
    primary_skill = isolated_home / ".codex" / "skills" / "review"
    primary_skill.mkdir(parents=True)
    (primary_skill / "SKILL.md").write_text("# Primary\n", encoding="utf-8")
    account_skill = isolated_home / ".codex-account-2" / "skills" / "review"
    account_skill.mkdir(parents=True)
    (account_skill / "SKILL.md").write_text("# Account override\n", encoding="utf-8")

    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)

    assert (account_skill / "SKILL.md").read_text(encoding="utf-8") == "# Account override\n"


def test_create_opens_login_console_instead_of_browser(isolated_home):
    """Create opens the press-Enter login console for the new account.

    Parameters: isolated_home - temporary home and tracker state.
    Returns: None.
    """
    print(f"isolated_home={isolated_home}")
    spawned: list[dict] = []

    def fake_spawn(command, **kwargs):
        """Record one terminal launch.

        Parameters: command - terminal shell command; kwargs - launcher options.
        Returns: 0, a successful launch.
        """
        print(f"command={command} kwargs={kwargs}")
        spawned.append({"command": command, **kwargs})
        print(0)
        return 0

    created = create_instance(open_login=True, spawn_terminal=fake_spawn)
    assert created["id"] == 2
    assert len(spawned) == 1
    command = spawned[0]["command"]
    assert "login-console 2" in command
    assert "codex_account_instances.py" in command
    assert " login\"" not in command and "codex login" not in command
    assert spawned[0]["kind"] == "codex"
    assert spawned[0]["title"] == "Codex login [2]"
    assert spawned[0]["close_on_child_exit"] is True
    print(None)


def test_create_reuses_lowest_unused_id(isolated_home):
    """Removing 2 and creating again reuses id 2 instead of growing forever."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    remove_instance(2)
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    assert created["id"] == 2
    assert [row["id"] for row in list_instances()] == [1, 2, 3]


def test_remove_deletes_extra_home_and_refuses_primary(isolated_home):
    """Remove deletes an extra home; instance 1 cannot be removed."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    home = Path(created["home"])
    assert home.is_dir()
    with pytest.raises(CodexInstanceError, match="cannot remove"):
        remove_instance(1)
    removed = remove_instance(2)
    assert removed["id"] == 2
    assert not home.exists()
    assert [row["id"] for row in list_instances()] == [1]


def test_remove_keep_home_leaves_directory(isolated_home):
    """``keep_home`` drops the registry row without deleting the directory."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    home = Path(created["home"])
    remove_instance(2, keep_home=True)
    assert home.is_dir()
    assert [row["id"] for row in list_instances()] == [1]


def test_list_reports_login_from_auth_without_exposing_token(isolated_home):
    """List shows a logged-in email from the id_token and never stores the JWT."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    token = _fake_jwt({"email": "trial@example.com"})
    auth = isolated_home / ".codex-account-2" / "auth.json"
    auth.write_text(json.dumps({"tokens": {"id_token": token}}), encoding="utf-8")
    rows = {row["id"]: row for row in list_instances()}
    assert rows[2]["logged_in"] is True
    assert rows[2]["account"] == "trial@example.com"
    rendered = format_instance_list(list_instances())
    assert "trial@example.com" in rendered
    assert "eyJ" not in rendered
    assert token not in rendered


def test_instance_remove_without_id_fails(isolated_home, capsys):
    """``ca instance remove`` without an index prints usage and exits 2."""
    tracker = load_tracker()
    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "instance", "remove"]))
    err = capsys.readouterr().err
    assert result == 2
    assert "remove" in err.lower()
