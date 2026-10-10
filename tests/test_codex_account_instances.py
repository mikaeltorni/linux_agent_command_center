"""Tests for isolated ChatGPT Codex account instances.

``acc ca instance create/list/remove`` provisions extra ``CODEX_HOME``
directories so multiple ChatGPT logins can run at once. ``ACC_CODEX_INSTANCE``
selects which home ``ca``/``cr``/``cac`` and bare ``codex`` use. Tests never
open a terminal: login spawn is injected.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from codex_account_instances import (
    INSTANCE_ENV,
    CodexInstanceError,
    create_instance,
    format_instance_list,
    list_instances,
    login_shell_command,
    remove_instance,
    resolve_selected_instance,
    run_instance_command,
    select_instance,
    selected_codex_home,
    selected_instance_id,
)
from tracker_sessions import get_session, get_session_by_tmux_name, record_session


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def load_tracker():
    """Load the extensionless tracker script as a Python module."""
    path = SCRIPTS / "codex-agent-tracker"
    spec = importlib.util.spec_from_file_location("codex_account_instance_tracker", path)
    if spec is None or spec.loader is None:
        spec = importlib.util.spec_from_loader(
            "codex_account_instance_tracker",
            SourceFileLoader("codex_account_instance_tracker", str(path)),
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_jwt(payload: dict) -> str:
    """Return an unsigned JWT whose payload is ``payload``."""
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{body}.sig"


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Point HOME and tracker state at a throwaway directory."""
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "tracker-state"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state))
    monkeypatch.setenv(INSTANCE_ENV, "1")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return home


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


def test_create_opens_login_terminal_with_isolated_env(isolated_home):
    """Create opens one terminal whose command logs into the new CODEX_HOME."""
    spawned: list[dict] = []

    def fake_spawn(command, **kwargs):
        spawned.append({"command": command, **kwargs})
        return 0

    created = create_instance(open_login=True, spawn_terminal=fake_spawn)
    assert created["id"] == 2
    assert len(spawned) == 1
    command = spawned[0]["command"]
    assert created["home"] in command
    assert "CODEX_HOME=" in command
    assert "codex login" in command
    assert "AGENT_COMMAND_CENTER_RAW_LAUNCH=1" in command
    assert "CODEX_AGENT_SKIP_TRACKER=1" in command
    assert spawned[0]["kind"] == "codex"
    assert "Codex login" in spawned[0]["title"]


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


def test_resolve_selected_instance_uses_env(isolated_home, monkeypatch):
    """ACC_CODEX_INSTANCE selects the matching isolated home."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    monkeypatch.setenv(INSTANCE_ENV, "2")
    selected = resolve_selected_instance()
    assert selected["id"] == 2
    assert selected["home"] == created["home"]
    assert selected_codex_home() == created["home"]


def test_resolve_rejects_unknown_instance(isolated_home, monkeypatch):
    """An unknown ACC_CODEX_INSTANCE fails before any Codex process starts."""
    list_instances()
    monkeypatch.setenv(INSTANCE_ENV, "9")
    with pytest.raises(CodexInstanceError, match="unknown Codex instance 9"):
        resolve_selected_instance()


def test_login_shell_command_isolates_home(isolated_home):
    """The login command must not recurse through ACC wrappers."""
    command = login_shell_command("/tmp/codex-account-2")
    assert "CODEX_HOME=" in command
    assert "/tmp/codex-account-2" in command
    assert "codex login" in command
    assert "AGENT_COMMAND_CENTER_RAW_LAUNCH=1" in command
    assert "CODEX_AGENT_SKIP_TRACKER=1" in command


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


def test_ca_instance_list_is_not_a_launch_prompt(isolated_home, monkeypatch, capsys):
    """``ca instance list`` must not be treated as a Codex prompt."""
    tracker = load_tracker()
    launched: list[dict] = []
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda *args, **kwargs: launched.append({"args": args, "kwargs": kwargs}) or 0,
    )
    args = tracker.parse_args(["ca", "instance", "list"])
    result = tracker.cmd_launch_codex(args)
    out = capsys.readouterr().out
    assert result == 0
    assert launched == []
    assert "1" in out
    assert str(isolated_home / ".codex") in out


def test_ca_instance_create_and_remove_through_dispatcher(isolated_home, monkeypatch, capsys):
    """The dispatcher reserved word ``instance`` drives create and remove."""
    tracker = load_tracker()
    spawned: list[str] = []
    monkeypatch.setattr(
        tracker,
        "_spawn_codex_instance_login",
        lambda command, **kwargs: spawned.append(command) or 0,
    )
    create_args = tracker.parse_args(["ca", "instance", "create", "--label", "trial"])
    create_result = tracker.cmd_launch_codex(create_args)
    create_out = capsys.readouterr().out
    assert create_result == 0
    assert "instance 2" in create_out
    assert spawned and "codex login" in spawned[0]
    assert (isolated_home / ".codex-account-2").is_dir()

    remove_args = tracker.parse_args(["ca", "instance", "remove", "2"])
    remove_result = tracker.cmd_launch_codex(remove_args)
    assert remove_result == 0
    assert not (isolated_home / ".codex-account-2").exists()
    assert [row["id"] for row in list_instances()] == [1]


def test_oa_instance_create_stays_a_prompt(monkeypatch):
    """OpenRouter ``oa instance create`` is a normal prompt, not account management."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt) or 0,
    )
    result = tracker.cmd_launch_codex(tracker.parse_args(["oa", "instance", "create"]))
    assert result == 0
    assert captured["kind"] == "openrouter"
    assert captured["prompt"] == "instance create"


def test_ca_hello_still_launches(monkeypatch):
    """A normal ``ca`` prompt is unchanged by the instance reserved word."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt) or 0,
    )
    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "hello", "world"]))
    assert result == 0
    assert captured["kind"] == "codex"
    assert captured["prompt"] == "hello world"


def test_instance_remove_without_id_fails(isolated_home, capsys):
    """``ca instance remove`` without an index prints usage and exits 2."""
    tracker = load_tracker()
    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "instance", "remove"]))
    err = capsys.readouterr().err
    assert result == 2
    assert "remove" in err.lower()


def test_launch_env_uses_selected_codex_home(isolated_home, monkeypatch):
    """``ACC_CODEX_INSTANCE=2`` copies that home into the persistent launch env."""
    tracker = load_tracker()
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    monkeypatch.setenv(INSTANCE_ENV, "2")
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == created["home"]
    assert env[INSTANCE_ENV] == "2"


def test_launch_env_default_stays_primary(isolated_home):
    """Unset ACC_CODEX_INSTANCE keeps Codex on ~/.codex."""
    tracker = load_tracker()
    list_instances()
    env = tracker.agent_metadata_env("codex", "/repo", "repo", 1)
    assert env["CODEX_HOME"] == str(isolated_home / ".codex")
    assert env[INSTANCE_ENV] == "1"


def test_unknown_instance_env_fails_metadata(isolated_home, monkeypatch):
    """Launch metadata refuses a missing instance instead of falling back."""
    tracker = load_tracker()
    list_instances()
    monkeypatch.setenv(INSTANCE_ENV, "4")
    with pytest.raises(tracker.CodexInstanceError, match="unknown Codex instance 4"):
        tracker.agent_metadata_env("codex", "/repo", "repo", 1)


def test_help_documents_instance_env_and_commands():
    """``acc help`` must mention the instance commands and selector env var."""
    tracker = load_tracker()
    import acc_help

    text = acc_help.render_reference(tracker._build_parser(), tracker.AGENT_TYPES)
    assert "ACC_CODEX_INSTANCE" in text
    assert "ca instance" in text
    assert "ca2" in text
    # The launch-free login switch is documented next to the launch commands.
    assert "cat2" in text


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


@pytest.mark.parametrize("command, instance_id", [("ca", "1"), ("ca1", "1"), ("ca2", "2")])
def test_bare_codex_launch_defers_model_to_account_rate_limit(
    isolated_home, monkeypatch, command, instance_id
):
    """Bare Codex launches defer model selection while keeping xhigh effort."""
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
        "effort": "xhigh",
    }
    assert os.environ[INSTANCE_ENV] == instance_id


def test_no_flag_ca1_argv_pins_luna_xhigh(isolated_home, monkeypatch):
    """``ca1`` must put Luna and xhigh on the shipped Codex argv."""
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
    assert argv[argv.index("-m") + 1] == "gpt-6-luna"
    assert ("-c", 'model_reasoning_effort="xhigh"') in list(zip(argv, argv[1:]))
    assert os.environ[INSTANCE_ENV] == "1"


def test_ca1_medium_flag_overrides_xhigh_on_argv(isolated_home, monkeypatch):
    """``ca1 -m`` still forwards medium instead of the xhigh default."""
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
        tracker.parse_args(["ca1", "-m", "override", "effort"])
    )

    assert result == 127
    argv = list(commands[0])
    assert argv[argv.index("-m") + 1] == "gpt-6-luna"
    assert ("-c", 'model_reasoning_effort="medium"') in list(zip(argv, argv[1:]))
    assert 'model_reasoning_effort="xhigh"' not in argv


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


def test_remove_selected_extra_falls_back_to_primary(isolated_home, monkeypatch):
    """Removing the selected extra instance returns later launches to id 1."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    select_instance(2)
    monkeypatch.delenv(INSTANCE_ENV, raising=False)
    remove_instance(2)
    assert selected_instance_id() == 1
    assert resolve_selected_instance()["id"] == 1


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


def _install_codex_account_launchers(home: Path):
    """Install ``codex1``..``codex9`` into ``home`` through the real installer.

    Args:
        home: Throwaway ``TARGET_HOME`` the launchers are generated under.

    Returns:
        The completed ``subprocess`` result for the installer invocation.
    """
    return subprocess.run(
        [
            "bash",
            "-c",
            'set -e; run_as_target() { "$@"; }; msg() { :; }; '
            'source "$1/lib/codex_wrapper.sh"; install_codex_account_launchers',
            "install-codex-account-launchers",
            str(ROOT),
        ],
        cwd=ROOT,
        env={**os.environ, "HOME": str(home), "TARGET_HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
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
