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


def test_vibe_recovery_requires_current_receipt(tmp_path, monkeypatch):
    """Only reopen an exact preboot request after a matching recovery attempt.
    Parameters: tmp_path - isolated conversation directory; monkeypatch - workflow adapters.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    import json
    import time
    import agent_workflow_status as workflow
    import session_worktree

    transcript = tmp_path / "native"
    transcript.mkdir()
    receipt = transcript / "recovery-attempts.json"
    row = {"runtime_session_id": "native"}
    boot = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    request = {"requested_at_ns": boot - 1000000000, "turn_id": "turn"}
    monkeypatch.setattr(workflow, "workflow_request_source", lambda entry: tmp_path / "plan.md")
    monkeypatch.setattr(workflow, "read_workflow_request", lambda plan: request)
    monkeypatch.setattr(workflow, "read_workflow_completion", lambda plan: {})
    finished = []
    monkeypatch.setattr(workflow, "finish_registered_workflow", lambda entry, end, root: finished.append(end))
    completed = boot + 1000000000
    for attempt, state, expected in [
        ("other", "open", ""), ("turn", "open", "turn"), ("turn", "complete", ""),
    ]:
        receipt.write_text(json.dumps({"turnId": attempt}))
        monkeypatch.setattr(session_worktree, "vibe_turn_recovery_state",
                            lambda *args, **kwargs: (state, completed))
        assert sessions.recover_vibe_resumed_turn(row, "native", transcript, tmp_path) == expected, state
        assert finished == ([completed / 1e9] if state == "complete" else []), state
    print(None, file=sys.stderr)


def test_exact_live_title_rejects_ambiguous_windows(monkeypatch):
    """Match only exact targets and never reconstruct an ambiguous live title.
    Parameters: monkeypatch - substitute session rows and live tmux names.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    rows = [{"summary": "Task", "tmux_name": name} for name in ("one", "two")]
    monkeypatch.setattr(sessions, "list_sessions", lambda root: rows)
    monkeypatch.setattr(sessions, "_session_worktree_path", lambda entry: "/project")
    from unittest.mock import Mock
    monkeypatch.setattr(sessions, "session_window_title", Mock(side_effect=AssertionError("unexpected title scan")))
    names = {"=one:": "Task", "=two:": "Other"}
    monkeypatch.setattr(sessions, "current_tmux_window_name", names.__getitem__)
    assert sessions.resolve_transfer_session_by_window_title("Task")["tmux_name"] == "one"
    names["=two:"] = "Task"
    assert sessions.resolve_transfer_session_by_window_title("Task") is None
    print(None, file=sys.stderr)


def test_focused_worktree_status(monkeypatch):
    """Keep distinct notices for missing, empty and unreadable worktree lists.
    Parameters: monkeypatch - replace lookup and Git queries.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    from unittest.mock import Mock

    for entry, error, expected in [
        (None, None, "No ACC session matches the focused window."),
        ({}, None, "No linked worktrees."),
        ({}, OSError(), "Could not list worktrees."),
    ]:
        monkeypatch.setattr(sessions, "resolve_session_by_window_title", lambda title, root: entry)
        monkeypatch.setattr(sessions, "worktree_list_text_for_entry", Mock(return_value=" ", side_effect=error))
        assert sessions.worktree_list_text_for_title("Task") == expected, expected
    print(None, file=sys.stderr)
