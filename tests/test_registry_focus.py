"""Registry reference precedence and isolated X11 window discovery."""

import subprocess
import sys

import tracker_sessions as sessions


def test_focused_kitty_title(monkeypatch):
    """Read only Kitty titles from an active window.
    Parameters: monkeypatch - replace X11 queries.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    for window, app, expected in [
        ("0x0", "kitty", ""),
        ("0xAb", "terminal", ""),
        ("0xAb", "KiTTY", "Project A"),
    ]:
        replies = iter([
            f"window id # {window}",
            f'WM_CLASS(STRING) = "acc", "{app}"\n_NET_WM_NAME(UTF8_STRING) = " Project A "',
        ])
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0, next(replies)))
        assert sessions.focused_kitty_window_title() == expected, (window, app)
    print(None, file=sys.stderr)


def test_reference_priority(tmp_path, monkeypatch):
    """Distinguish exact tmux lookup from transfer ID priority.
    Parameters: tmp_path - isolated registry directory, monkeypatch - replace pane inspection.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setattr(sessions, "_session_worktree_path", lambda entry: "/project")
    with sessions.locked_registry(tmp_path) as data:
        data["sessions"].update({
            "source": {"id": "source", "tmux_name": "other"},
            "peer": {"id": "peer", "tmux_name": "source"},
        })
    assert sessions.get_session_by_tmux_name(" source ", tmp_path)["id"] == "peer"
    assert sessions.resolve_transfer_session(" source ", tmp_path)["id"] == "source"
    for missing in (" ", "sour"):
        assert sessions.resolve_transfer_session(missing, tmp_path) is None, missing
    print(None, file=sys.stderr)
