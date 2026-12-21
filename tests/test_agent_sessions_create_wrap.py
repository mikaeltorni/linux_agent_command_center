"""test_agent_sessions checks: create_wrap scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


def test_browse_empty_sessions_shows_zenity_info(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    called: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(tracker_sessions, "zenity_info", lambda message: called.append(message))
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: False)

    assert tracker_sessions.browse_sessions_interactive([]) == 0
    assert called and "No agent sessions recorded yet" in called[0]


def test_create_tmux_agent_session_chains_remain_on_exit(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(argv, check=False, **_kwargs):
        calls.append(list(argv))
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    assert tracker_sessions.create_tmux_agent_session(
        "acc-codex-deadbeef",
        "/repo",
        ["/bin/agent-command-center", "session-exec", "--kind", "codex"],
    ) == 0
    assert calls
    assert calls[0][:6] == ["tmux", "set-option", "-g", "history-limit", "2147483647", ";"]
    argv = ["tmux", *calls[0][6:]]
    assert argv[:4] == ["tmux", "new-session", "-d", "-s"]
    assert "remain-on-exit" in argv
    assert "on" in argv
    semi = argv.index(";")
    assert argv[semi + 1 : semi + 5] == ["set-option", "-t", "acc-codex-deadbeef", "remain-on-exit"]
    assert [
        ";",
        "set-option",
        "-t",
        "acc-codex-deadbeef",
        "history-limit",
        str(tracker_sessions.SESSION_HISTORY_LIMIT),
    ] == argv[-6:]


def test_create_tmux_agent_session_quiet_suppresses_tmux_output(monkeypatch):
    """Background probe sessions do not leak tmux errors to the caller."""
    captured = {}

    def fake_run(argv, **kwargs):
        captured.update(argv=argv, kwargs=kwargs)

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)

    assert tracker_sessions.create_tmux_agent_session(
        "acc-ratelimit-1-test",
        "/repo",
        ["/bin/agent-command-center", "ca"],
        quiet=True,
    ) == 0
    assert captured["kwargs"]["stdout"] is tracker_sessions.subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] is tracker_sessions.subprocess.DEVNULL


def test_two_sequential_wraps_keep_first_session_live(monkeypatch, tmp_path):
    """Keep two wrapped sessions live with independent workflow files outside the checkout.

    Parameters: monkeypatch - isolated launch environment; tmp_path - test storage.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from agent_workflow_status import restart_registered_workflow

    project = tmp_path / "repo"
    project.mkdir()
    state = tmp_path / "tracker"
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(state))
    monkeypatch.delenv("TMUX", raising=False)
    created: list[str] = []
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        if argv[0] == "tmux" and "new-session" in argv:
            created.append(argv[argv.index("-s") + 1])
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    def fake_has_session(name: str) -> bool:
        return name in live_sessions

    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", fake_has_session)
    monkeypatch.setattr(
        tracker_sessions,
        "attach_tmux_session",
        lambda _name, window_title="": 0,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda _session_id, root=None, route_monitor=False: 0,
    )

    common = {
        "project_path": str(project),
        "project_name": "repo",
        "env": {},
        "command": ["codex", "work"],
        "tracker_executable": "/bin/agent-command-center",
        "root": state,
    }
    assert tracker_sessions.wrap_launch_in_tmux(kind="codex", summary="first", **common) == 0
    first_name = created[0]
    assert tracker_sessions.wrap_launch_in_tmux(kind="codex", summary="second", **common) == 0
    assert len(created) == 2
    assert created[0] != created[1]
    assert first_name in live_sessions
    rows = tracker_sessions.list_sessions(root=state)
    assert len(rows) == 2
    workflow_files = {row["launch_env"]["ACC_WORKFLOW_FILE"] for row in rows}
    assert len(workflow_files) == 2
    for row in rows:
        plan = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
        assert plan == state / "workflow" / f"{row['id']}.md"
        assert restart_registered_workflow(row, 1.0, state)
        assert plan.with_suffix(".request.json").is_file()
        assert plan.with_suffix(".request.lock").is_file()
    assert not tuple(project.iterdir())
    assert all(path.endswith(".md") for path in workflow_files)
    assert tracker_sessions.session_status(rows[0]) == "live"
    assert tracker_sessions.session_status(rows[1]) == "live"
    print(None)


def test_notes_wrap_attaches_in_place_even_with_other_live_sessions(monkeypatch, tmp_path, capsys):
    """Verify in-place attachment for a Notes launch.

    Parameters: monkeypatch - launch doubles; tmp_path - isolated tracker state; capsys - captured terminal output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}", file=sys.stderr)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Existing",
        tmux_name="acc-codex-existing01",
        session_id="existing01",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    live_sessions = {"acc-codex-existing01"}

    def fake_run(argv, check=False, **_kwargs):
        """Record simulated tmux sessions for the launch check.

        Parameters: argv - private command; check - subprocess error mode; _kwargs - runner options.
        Returns: successful simulated command result.
        """
        print(f"argv=<redacted command> check={check} _kwargs=<redacted options>", file=sys.stderr)
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        print("returncode=0 stdout=", file=sys.stderr)
        return Result()

    attached: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)

    def fake_attach(name, window_title=""):
        """Record which tmux session receives the attachment.

        Parameters: name - tmux session; window_title - private terminal label.
        Returns: zero on simulated attachment.
        """
        print(f"name={name} window_title=<redacted title>", file=sys.stderr)
        attached.append(name)
        print(0, file=sys.stderr)
        return 0

    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", fake_attach)
    monkeypatch.setattr(
        tracker_sessions,
        "current_window_wm_class",
        lambda: "kitty-agent-ca",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("new terminal attach")),
    )

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        env={"KBW_NOTES_FILE": "/tmp/notes.json"},
        command=["codex", "new task"],
        summary="New task",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(attached) == 1
    assert "new terminal" not in capsys.readouterr().err
    print(None, file=sys.stderr)


def test_prune_greeting_harness_sessions_removes_matching_rows(monkeypatch, tmp_path):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/home/mk/projects/installation_scripts",
        project_name="Installation scripts",
        summary="Greeting user",
        tmux_name="acc-codex-greet001",
        session_id="greet001",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="grok",
        project_path="/home/mk/projects/agent_command_center",
        project_name="Agent command center",
        summary="Persistent tmux session recovery",
        tmux_name="acc-grok-goal0001",
        session_id="goal0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    killed: list[str] = []
    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", lambda name: killed.append(name))
    pruned = tracker_sessions.prune_greeting_harness_sessions(root=tmp_path)
    assert pruned == ["greet001"]
    assert killed == ["acc-codex-greet001"]
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Persistent tmux session recovery"


def test_wrap_spawn_new_terminal_when_inside_tmux(monkeypatch, tmp_path):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("TMUX", "/tmp/tmux-0/default,123,0")
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    routed: list[tuple[str, bool]] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)
    monkeypatch.setattr(
        tracker_sessions,
        "attach_tmux_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("in-place attach")),
    )
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, root=None, route_monitor=False: routed.append(
            (session_id, route_monitor)
        )
        or 0,
    )

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        env={},
        command=["codex", "nested"],
        summary="Nested",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(routed) == 1
    assert routed[0][1] is True


def test_notes_wrap_attaches_in_place_for_first_session(monkeypatch, tmp_path, capsys):
    """Verify in-place attachment for a Notes launch.

    Parameters: monkeypatch - launch doubles; tmp_path - isolated tracker state; capsys - captured terminal output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}", file=sys.stderr)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        """Record simulated tmux sessions for the launch check.

        Parameters: argv - private command; check - subprocess error mode; _kwargs - runner options.
        Returns: successful simulated command result.
        """
        print(f"argv=<redacted command> check={check} _kwargs=<redacted options>", file=sys.stderr)
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        print("returncode=0 stdout=", file=sys.stderr)
        return Result()

    attached: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)

    def fake_attach(name, window_title=""):
        """Record which tmux session receives the attachment.

        Parameters: name - tmux session; window_title - private terminal label.
        Returns: zero on simulated attachment.
        """
        print(f"name={name} window_title=<redacted title>", file=sys.stderr)
        attached.append(name)
        print(0, file=sys.stderr)
        return 0

    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", fake_attach)
    monkeypatch.setattr(
        tracker_sessions,
        "current_window_wm_class",
        lambda: "kitty-agent-ca",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("new terminal attach")),
    )

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        env={"KBW_IN_PROGRESS_NOTE_ID": "note-1"},
        command=["codex", "solo"],
        summary="Solo",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(attached) == 1
    assert "new terminal" not in capsys.readouterr().err
    print(None, file=sys.stderr)


def test_notes_linked_plain_kitty_wrap_uses_branded_new_terminal(monkeypatch, tmp_path):
    """Command-line ga in a notes project must not keep a generic Kitty icon."""
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    live_sessions: set[str] = set()
    routed: list[str] = []
    closed: list[bool] = []

    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(
        tracker_sessions, "tmux_has_session", lambda name: name in live_sessions
    )
    monkeypatch.setattr(
        tracker_sessions,
        "create_tmux_agent_session",
        lambda name, _path, _argv: live_sessions.add(name) or 0,
    )
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", lambda *_a: None)
    monkeypatch.setattr(tracker_sessions, "current_window_wm_class", lambda: "kitty")
    monkeypatch.setattr(
        tracker_sessions,
        "attach_tmux_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("in-place attach")),
    )
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, **_kwargs: routed.append(session_id) or 0,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "close_launching_kitty_window",
        lambda: closed.append(True) or True,
    )

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        env={
            "KBW_NOTES_FILE": "/tmp/notes.json",
            "KBW_IN_PROGRESS_NOTE_ID": "note-cli",
        },
        command=["grok", "fix", "icons"],
        summary="Fix icons",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(routed) == 1
    assert closed == [True]
