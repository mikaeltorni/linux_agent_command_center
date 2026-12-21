"""OpenCode terminal theme behavior at the tracked child boundary."""

import argparse
import json
from unittest.mock import Mock

import pytest

from test_agent_sessions_common import load_tracker_module
from test_acc_help import _reference


@pytest.mark.parametrize("suffix", [
    ["--prompt", "two words"], ["--continue"], ["--session", "ses_example"],
])
def test_session_exec_shows_logo_without_rewriting_cli_settings(tmp_path, monkeypatch, suffix):
    """Cover fresh, resumed and restored OpenCode processes.

    Parameters: tmp_path - isolated config root; monkeypatch - child substitutions; suffix - native arguments.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} suffix={suffix}")
    tracker = load_tracker_module()
    for name in ("require_git_project_root", "cmd_start", "cmd_finish", "append_log"):
        monkeypatch.setattr(tracker, name, lambda *_: None)
    monkeypatch.setattr(tracker.os, "chdir", lambda *_: None)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("OPENCODE_CLI_CONFIG_CONTENT", '{"animations":false}')
    monkeypatch.setenv("AGENT_COMMAND_CENTER_KITTY_BACKGROUND_LOGO", "1")
    config = tmp_path / "opencode" / "cli.json"
    config.parent.mkdir()
    config.write_text('{"tabs":{}}')
    run = Mock()
    run.return_value.returncode = 0
    monkeypatch.setattr(tracker.subprocess, "run", run)
    argv = ["opencode", "--standalone", "--auto", *suffix]
    with pytest.raises(SystemExit) as result:
        tracker.cmd_session_exec(argparse.Namespace(
            kind="opencode", project=str(tmp_path), env_json='{"OPENCODE_MODEL":"opencode-go/glm-5.2"}',
            command=argv,
        ))
    assert result.value.code == 0
    assert run.call_args.args[0] == argv
    child = run.call_args.kwargs["env"]
    overrides = json.loads(child["OPENCODE_CLI_CONFIG_CONTENT"])
    assert overrides == {"animations": False, "theme": {"name": "acc-kitty"}}
    theme = json.loads((config.parent / "themes/acc-kitty.json").read_text())
    assert theme["theme"]["background"] == "none"
    assert config.read_text() == '{"tabs":{}}'
    second = {"XDG_CONFIG_HOME": str(tmp_path)}
    tracker.terminal_history_command("opencode", argv, second)
    assert json.loads(second["OPENCODE_CLI_CONFIG_CONTENT"]) == {"theme": {"name": "acc-kitty"}}
    print(None)


def test_opencode_background_respects_opt_out_and_explicit_settings(tmp_path):
    """Avoid theme changes on disabled, headless or explicitly configured launches.

    Parameters: tmp_path - isolated configuration directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = load_tracker_module()
    for args, extra, saved in [
        (["run"], {}, "{}"),
        (["--standalone"], {"AGENT_COMMAND_CENTER_KITTY_BACKGROUND_LOGO": "off"}, "{}"),
        (["--standalone"], {"OPENCODE_CLI_CONFIG_CONTENT": '{"theme":{"name":"custom"}}'}, "{}"),
        (["--standalone"], {}, '{"theme":{"name":"custom"}}'),
        (["--standalone"], {}, "malformed"),
    ]:
        env = {"OPENCODE_CONFIG_DIR": str(tmp_path), **extra}
        (tmp_path / "cli.json").write_text(saved)
        before = env.copy()
        tracker.terminal_history_command("opencode", ["opencode", *args], env)
        assert before == env, args
        assert not (tmp_path / "themes").exists()
    print(None)


def test_opencode_help_explains_background():
    """Expose the theme default and opt-out in terminal help.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    for topic in (None, "oca", "env"):
        assert "acc-kitty" in _reference(topic)
    print(None)
