"""test_codex_account_instances checks: shortcuts scenarios (split from tests/test_codex_account_instances.py)."""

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


def test_ca2_shortcut_selects_instance_two(isolated_home):
    """``ca2 hello world`` is ``ca`` with ACC_CODEX_INSTANCE=2."""
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    args = tracker.parse_args(["ca2", "hello", "world"])
    assert args.command == "ca"
    assert args.prompt == ["hello", "world"]
    assert args.codex_account_instance == "2"
    tracker.apply_codex_instance_arg(args)
    assert os.environ[INSTANCE_ENV] == "2"
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == created["home"]
    assert env[INSTANCE_ENV] == "2"


def test_ca1_shortcut_selects_primary(isolated_home):
    """``ca1`` pins the original ~/.codex home."""
    tracker = load_tracker()
    list_instances()
    args = tracker.parse_args(["ca1", "hello"])
    assert args.command == "ca"
    assert args.codex_account_instance == "1"
    tracker.apply_codex_instance_arg(args)
    assert os.environ[INSTANCE_ENV] == "1"
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == str(isolated_home / ".codex")
    assert env[INSTANCE_ENV] == "1"


def test_cx1_matches_ca1_with_model_and_effort_flags(isolated_home):
    """``cx1`` uses the shared Codex parser for the shown command form."""
    tracker = load_tracker()
    list_instances()

    args = tracker.parse_args(["cx1", "-6", "-l", "hi"])

    assert args.command == "cx"
    assert args.prompt == ["hi"]
    assert args.model == "gpt-6-astra"
    assert args.reasoning_effort == "low"
    assert args.codex_account_instance == "1"
    assert args.persist_codex_account_instance is True
    tracker.apply_codex_instance_arg(args)
    assert os.environ[INSTANCE_ENV] == "1"
    assert selected_instance_id() == 1


def test_cx2_persists_selection_and_bare_cx_reuses_it(isolated_home, monkeypatch):
    """``cx2`` selects account 2 and bare ``cx`` follows that selection."""
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)

    numbered = tracker.parse_args(["cx2", "first", "prompt"])
    assert numbered.command == "cx"
    assert numbered.codex_account_instance == "2"
    assert numbered.persist_codex_account_instance is True
    tracker.apply_codex_instance_arg(numbered)
    assert selected_instance_id() == 2

    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    bare = tracker.parse_args(["cx", "second", "prompt"])
    assert bare.command == "cx"
    assert not hasattr(bare, "codex_account_instance")
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env[INSTANCE_ENV] == "2"
    assert env["CODEX_HOME"] == created["home"]


def test_no_flag_ca1_argv_pins_astra_medium(isolated_home, monkeypatch):
    """``ca1`` puts GPT-6.3 Astra and medium reasoning on the shipped Codex argv.

    Parameters: isolated_home - isolated account home; monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} monkeypatch={monkeypatch}")
    tracker = load_tracker()
    list_instances()
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *a, **k: None)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append(command),
    )

    result = tracker.cmd_launch_codex(tracker.parse_args(["ca1", "probe"]))

    assert result == 127
    argv = list(commands[0])
    assert argv[argv.index("-m") + 1] == "gpt-6.3-astra"
    assert ("-c", 'model_reasoning_effort="medium"') in list(zip(argv, argv[1:]))
    assert os.environ[INSTANCE_ENV] == "1"
    print(None)


def test_ca1_forwards_explicit_high_on_argv(isolated_home, monkeypatch):
    """``ca1 -h`` forwards high instead of the medium default.

    Parameters: isolated_home - isolated account home; monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"isolated_home={isolated_home} monkeypatch={monkeypatch}")
    tracker = load_tracker()
    list_instances()
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *a, **k: None)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append(command),
    )

    result = tracker.cmd_launch_codex(
        tracker.parse_args(["ca1", "-h", "override", "effort"])
    )

    assert result == 127
    argv = list(commands[0])
    assert argv[argv.index("-m") + 1] == "gpt-6.3-astra"
    assert ("-c", 'model_reasoning_effort="high"') in list(zip(argv, argv[1:]))
    assert 'model_reasoning_effort="medium"' not in argv
    print(None)


def test_codex_default_model_and_effort_allow_overrides():
    """Explicit current model and effort flags still replace the defaults.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker()

    args = tracker.parse_args(["ca1", "--model", "gpt-6.1-sol", "-h", "override"])

    assert args.model == "gpt-6.1-sol"
    assert args.reasoning_effort == "high"
    print(None)


def test_ca2_keeps_flags_and_multiword_prompt(isolated_home, monkeypatch):
    """Instance shortcuts still join flags and multi-word prompts like ``ca``."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(
            kind=kind, prompt=prompt, effort=kwargs.get("reasoning_effort")
        )
        or 0,
    )
    result = tracker.cmd_launch_codex(tracker.parse_args(["ca2", "-l", "hello", "world"]))
    assert result == 0
    assert captured["kind"] == "codex"
    assert captured["prompt"] == "hello world"
    assert captured["effort"] == "low"
    assert os.environ[INSTANCE_ENV] == "2"


def test_cr2_and_cac2_rewrite_to_family_commands(isolated_home, monkeypatch):
    """``cr2`` and ``cac2`` override one launch without changing plain ``ca``."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    cr_args = tracker.parse_args(["cr2"])
    assert cr_args.command == "cr"
    assert cr_args.codex_account_instance == "2"
    tracker.apply_codex_instance_arg(cr_args)
    assert os.environ[INSTANCE_ENV] == "2"
    assert selected_instance_id() == 1
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    cac_args = tracker.parse_args(["cac2", "ship", "it"])
    assert cac_args.command == "cac"
    assert cac_args.commit_mode is True
    assert cac_args.codex_account_instance == "2"
    tracker.apply_codex_instance_arg(cac_args)
    assert os.environ[INSTANCE_ENV] == "2"
    assert selected_instance_id() == 1


def test_unknown_ca9_fails_before_launch(isolated_home):
    """``ca9`` does not invent an instance; selection fails before launch."""
    tracker = load_tracker()
    list_instances()
    args = tracker.parse_args(["ca9", "hello"])
    assert args.codex_account_instance == "9"
    with pytest.raises(tracker.CodexInstanceError, match="unknown Codex instance 9"):
        tracker.apply_codex_instance_arg(args)


def test_wrapper_template_pins_instance_from_command_name():
    """Generated numbered wrappers must let the dispatcher own selection."""
    text = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "ca${instance_id}" in text or "ca1" in text
    assert r"^(ca|cx|cr|cac)([0-9]+)" not in text
    assert '"cat${instance_id}"' in text
    assert 'rm -f "$bin_dir/cat${instance_id}"' not in text


def test_ca2_then_plain_ca_reuses_instance_two(isolated_home, monkeypatch):
    """After ``ca2``, a following ``ca`` launch uses instance 2 without the env var."""
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    tracker.apply_codex_instance_arg(tracker.parse_args(["ca2", "first"]))
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    assert selected_instance_id() == 2
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == created["home"]
    assert env[INSTANCE_ENV] == "2"
    args = tracker.parse_args(["ca", "-l", "second", "task"])
    assert args.command == "ca"
    assert getattr(args, "codex_account_instance", None) is None
    assert args.prompt == ["second", "task"]
    assert args.reasoning_effort == "low"


def test_ca1_reselects_primary_for_later_ca(isolated_home, monkeypatch):
    """``ca1`` after ``ca2`` points later ``ca`` launches back at ~/.codex."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    tracker.apply_codex_instance_arg(tracker.parse_args(["ca2", "on-two"]))
    tracker.apply_codex_instance_arg(tracker.parse_args(["ca1", "on-one"]))
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    assert selected_instance_id() == 1
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == str(isolated_home / ".codex")


def test_list_marks_the_selected_instance(isolated_home):
    """The instance list marks which account later ``ca`` launches will use."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    select_instance(2)
    rows = {row["id"]: row for row in list_instances()}
    assert rows[1]["selected"] is False
    assert rows[2]["selected"] is True
    rendered = format_instance_list(list_instances())
    assert "*" in rendered
    assert "2" in rendered


def test_cat2_switches_the_login_without_launching(isolated_home, capsys, monkeypatch):
    """``cat2`` persists the account so a later bare ``codex`` run uses it."""
    tracker = load_tracker()
    # A bare `codex` run inherits no per-launch override, so the persisted
    # selection alone must decide the home.
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    args = tracker.parse_args(["cat2"])
    assert args.command == "codex-select"
    assert tracker.run_cli(args) == 0
    assert selected_instance_id() == 2
    assert selected_codex_home() == created["home"]
    assert "selected Codex instance 2" in capsys.readouterr().out


def test_cat1_switches_back_to_the_primary_login(isolated_home):
    """``cat1`` restores the original ``~/.codex`` account for later runs."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    tracker.run_cli(tracker.parse_args(["cat2"]))
    assert selected_instance_id() == 2
    assert tracker.run_cli(tracker.parse_args(["cat1"])) == 0
    assert selected_instance_id() == 1


def test_cat2_rejects_flags_and_prompts(isolated_home, capsys):
    """``catN`` never launches, so a prompt or flag is a usage error."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    assert tracker.run_cli(tracker.parse_args(["cat2", "-h", "fix", "it"])) == 2
    assert selected_instance_id() == 1
    assert "only switches the Codex login" in capsys.readouterr().err


def test_unknown_cat9_does_not_change_the_selection(isolated_home, capsys):
    """An unregistered id fails loudly and leaves the selection untouched."""
    tracker = load_tracker()
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    tracker.run_cli(tracker.parse_args(["cat2"]))
    assert tracker.run_cli(tracker.parse_args(["cat9"])) == 2
    assert selected_instance_id() == 2
    assert "unknown Codex instance 9" in capsys.readouterr().err
