"""Public session availability and restore context."""
import pytest

import tracker_sessions as sessions


@pytest.mark.parametrize("live,command,expected", [
    (True, [], "live"), (False, ["agent"], "reopen"), (False, [], "gone"),
])
def test_session_status(monkeypatch, live, command, expected):
    """Distinguish a live pane, restorable bookmark and missing session.
    Parameters: monkeypatch - isolated dependencies; live - pane existence;
        command - restored arguments; expected - public status.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} live={live} command=<private> expected={expected}")
    monkeypatch.setattr(sessions, "tmux_has_session", lambda name: live)
    monkeypatch.setattr(sessions, "build_restore_command", lambda row: command)
    assert sessions.session_status({"tmux_name": "demo"}) == expected
    print(None)


def test_non_codex_restore_preserves_launch_path():
    """Keep the original provider path and leave saved settings untouched.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    env = {"NUM": 1, "ACC_PROJECT_PATH": "/saved"}
    row = {"kind": "claude", "project_path": " /tree ", "launch_env": env}
    assert sessions.session_restore_context(row) == ("/tree", {"NUM": "1", "ACC_PROJECT_PATH": "/saved"})
    assert env == {"NUM": 1, "ACC_PROJECT_PATH": "/saved"}
    print(None)
