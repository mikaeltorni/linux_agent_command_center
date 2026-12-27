"""Provider argument checks independent of local accounts and session state."""

import sys

import pytest

import tracker_sessions as sessions


@pytest.mark.parametrize(("args", "boundary"), [
    (["--", "--literal"], 0),
    (["--config", "name=value", "--prompt", "words"], 2),
    (["--permission-mode", "bypassPermissions", "--model", "fable"], 4),
    (["--variant", "high", "resume"], 3),
    (["--session", "previous", "new task"], 2),
    (["--id", "task", ""], 3),
])
def test_launch_prefix_and_claude_insertion(args, boundary, monkeypatch):
    """Keep initial prompt syntax outside persistent options.
    Parameters: args - synthetic options and prompt, boundary - reusable argument count,
        monkeypatch - deterministic identity fixture.
    Returns: None.
    """
    print(f"args=<redacted> boundary={boundary} monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setattr(sessions.uuid, "uuid4", lambda: "fresh-id")
    command = ["claude", *args]
    prefix = ["claude", *args[:boundary]]
    assert sessions.launch_command_prefix(command) == prefix
    assert sessions.prepare_wrapped_launch_command("claude", command) == (
        [*prefix, "--session-id", "fresh-id", *args[boundary:]], "fresh-id",
    )
    assert command == ["claude", *args]
    print(None, file=sys.stderr)


@pytest.mark.parametrize(("kind", "args", "expected"), [
    ("claude", ["--resume", "conversation"], ""),
    ("claude", ["--fork-session", "--session-id", " original "], "original"),
    ("claude", ["--continue"], ""),
    ("codex", ["--session-id", "ignored"], ""),
])
def test_preserve_existing_launch(kind, args, expected, monkeypatch):
    """Keep resumed and non-Claude commands unchanged without allocating UUIDs.
    Parameters: kind - provider, args - existing options, expected - extracted ID,
        monkeypatch - fixture preventing unexpected UUID generation.
    Returns: None.
    """
    print(f"kind={kind} args=<redacted> expected={expected} monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setattr(sessions.uuid, "uuid4", lambda: pytest.fail("unexpected new identity"))
    command = [kind, *args]
    assert sessions.prepare_wrapped_launch_command(kind, command) == (command, expected)
    assert sessions.assigned_runtime_session_id({"kind": kind, "launch_command": command}) == expected
    print(None, file=sys.stderr)


@pytest.mark.parametrize("kind", ["antigravity", "codex"])
def test_persistent_session_exec_preserves_shell_arguments(kind):
    """Keep shell metacharacters literal and pass Antigravity's tracker root before startup.

    Parameters: kind - provider dispatched inside the pane.
    Returns: None.
    """
    print(f"kind={kind}", file=sys.stderr)
    import shlex

    env = {"Z": "é", "ACC_TRACKER_STATE_DIR": "/state dir"}
    command = ["tool", "", "a'b", "$(false)", "line\nbreak", "a@b", "雪"]
    argv = sessions.session_exec_argv("/tracker", kind, "/repo dir", env, command)
    prefix = ["env", "ACC_TRACKER_STATE_DIR=/state dir"] if kind == "antigravity" else []
    assert argv == [
        *prefix, "/tracker", "session-exec", "--kind", kind, "--project", "/repo dir",
        "--env-json", r'{"ACC_TRACKER_STATE_DIR": "/state dir", "Z": "\u00e9"}', *command,
    ]
    script = sessions.build_persistent_shell_command(argv)
    assert script.startswith(shlex.join(argv) + "; acc_status=$?; ")
    assert script.endswith("exec bash -l")
    print(None, file=sys.stderr)


def test_picker_environment_preserves_explicit_display_and_existing_path(tmp_path, monkeypatch):
    """Supply missing desktop settings without duplicating paths or overriding an empty display.

    Parameters: tmp_path - isolated runtime and home; monkeypatch - scoped process environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    import os

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DISPLAY", "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS")
    monkeypatch.setenv("PATH", "/usr/bin:/custom")
    (tmp_path / "bus").touch()
    sessions.ensure_gui_session_env()
    sessions.ensure_gui_session_env()
    assert os.environ["DISPLAY"] == ""
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={tmp_path}/bus"
    assert os.environ["PATH"] == f"/bin:/usr/local/bin:{tmp_path}/.local/bin:/usr/bin:/custom"
    print(None, file=sys.stderr)
