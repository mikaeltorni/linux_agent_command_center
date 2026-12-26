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
