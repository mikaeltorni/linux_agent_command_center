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
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from codex_account_instances import (
    INSTANCE_ENV,
    CodexInstanceError,
    configure_codex_priority,
    create_instance,
    format_instance_list,
    list_instances,
    move_instance,
    preferred_codex_instance,
    remove_instance,
    resolve_instance,
    resolve_selected_instance,
    run_instance_command,
    run_login_console,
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


def _fake_spawn_recorder(spawned: list[dict]):
    """Return a terminal launcher that records each launch.

    Parameters: spawned - list receiving one dict per launch.
    Returns: the launcher callable.
    """
    print(f"spawned={spawned}")

    def fake_spawn(command, **kwargs):
        """Record one terminal launch.

        Parameters: command - terminal shell command; kwargs - launcher options.
        Returns: 0, a successful launch.
        """
        print(f"command={command} kwargs={kwargs}")
        spawned.append({"command": command, **kwargs})
        print(0)
        return 0

    print(fake_spawn)
    return fake_spawn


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


class _ConsoleScript:
    """Scripted keyboard and ``codex login`` results for a login console."""

    def __init__(self, keys: list[str | None], results: list[int]):
        """Store the scripted keys and login exit statuses.

        Parameters: self - instance; keys - lines returned by Enter prompts,
            None meaning the console was closed; results - exit statuses
            returned by successive ``codex login`` runs.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} keys={keys} results={results}")
        self.keys = list(keys)
        self.results = list(results)
        self.events: list[str] = []
        self.envs: list[dict] = []
        print(None)

    def read_line(self, prompt: str = "") -> str:
        """Return the next scripted key line.

        Parameters: self - instance; prompt - prompt text shown to the user.
        Returns: the scripted line; raises EOFError for a closed console.
        """
        print(f"self={object.__repr__(self)} prompt={prompt!r}")
        self.events.append("enter-prompt")
        key = self.keys.pop(0)
        if key is None:
            raise EOFError
        print(key)
        return key

    def run_login(self, env: dict) -> int:
        """Record one ``codex login`` run and return its scripted status.

        Parameters: self - instance; env - environment the login runs with.
        Returns: the scripted exit status.
        """
        print(f"self={object.__repr__(self)} env_keys={sorted(env)}")
        self.events.append("codex-login")
        self.envs.append(dict(env))
        status = self.results.pop(0)
        print(status)
        return status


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


def _run_console_script(isolated_home: Path, argv: list[str], stdin: str) -> subprocess.CompletedProcess:
    """Run the installed-style console entrypoint with a fake ``codex``.

    Parameters: isolated_home - temporary HOME; argv - arguments after the
        script path; stdin - keyboard input fed to the console.
    Returns: the completed process.
    """
    print(f"isolated_home={isolated_home} argv={argv} stdin={stdin!r}")
    bin_dir = isolated_home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake = bin_dir / "codex"
    fake.write_text(
        "#!/bin/sh\n"
        'printf "%s %s\\n" "$*" "$CODEX_HOME" >> "$HOME/codex-calls.txt"\n'
        'mkdir -p "$CODEX_HOME" && printf "{}" > "$CODEX_HOME/auth.json"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    completed = subprocess.run(
        ["python3", str(SCRIPTS / "codex_account_instances.py"), *argv],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    print(completed)
    return completed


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
    assert spawned and "login-console 2" in spawned[0]
    assert "press Enter in the new console" in create_out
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
    assert "acc ca instance login N" in text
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


def _seed_state_agents(state_dir: Path, account_id: int, home: str) -> Path:
    """Write a volatile state.json with agent records bound to one account.

    Parameters: state_dir - tracker state root; account_id - account id to bind;
        home - account home path to bind.
    Returns: the state.json path.
    """
    print(f"state_dir={state_dir} account_id={account_id} home={home}")
    state_path = state_dir / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"agents": {
        "codex-a": {"kind": "codex", "codex_home": home, "codex_instance": account_id, "instance_number": 1},
        "codex-b": {"kind": "codex", "codex_home": home, "codex_instance": str(account_id), "instance_number": 2},
        "vibe-w": {"kind": "vibe", "instance_number": 4},
    }}))
    print(state_path)
    return state_path


def test_remove_clears_state_agent_bindings(isolated_home):
    """Remove also clears codex_home/codex_instance in state.json agent records, keeping window numbers."""
    created = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    state_path = _seed_state_agents(
        Path(os.environ["CODEX_AGENT_TRACKER_STATE_DIR"]), 2, str(created["home"])
    )
    remove_instance(2)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    agents = state["agents"]
    assert "codex_home" not in agents["codex-a"]
    assert "codex_instance" not in agents["codex-a"]
    assert agents["codex-a"]["instance_number"] == 1
    assert "codex_home" not in agents["codex-b"]
    assert "codex_instance" not in agents["codex-b"]
    assert agents["vibe-w"]["instance_number"] == 4
    print(None)


def test_move_rewrites_state_agent_bindings(isolated_home):
    """Move rewrites state.json agent bindings, preserving value types and window numbers."""
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    third = create_instance(open_login=False, spawn_terminal=lambda *_a, **_k: 0)
    state_path = _seed_state_agents(
        Path(os.environ["CODEX_AGENT_TRACKER_STATE_DIR"]), 4, str(third["home"])
    )
    remove_instance(3)
    move_instance(4, 3)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    agents = state["agents"]
    assert agents["codex-a"]["codex_home"] == str(isolated_home / ".codex-account-3")
    assert agents["codex-a"]["codex_instance"] == 3
    assert agents["codex-a"]["instance_number"] == 1
    assert agents["codex-b"]["codex_instance"] == "3"
    assert agents["vibe-w"]["instance_number"] == 4
    print(None)
