"""test_agent_sessions checks: wrap_launch scenarios (split from tests/test_agent_sessions.py)."""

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


def test_raw_cli_uses_new_terminal_but_notes_attach_in_place(monkeypatch, tmp_path):
    monkeypatch.delenv("TMUX", raising=False)
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Live",
        tmux_name="acc-codex-live0001",
        session_id="live0001",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    assert tracker_sessions.should_attach_in_new_terminal(root=tmp_path) is True
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"KBW_NOTES_FILE": "/tmp/notes.json"},
        kind="codex",
        window_class="kitty-agent-ca",
        root=tmp_path,
    ) is False
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"KBW_NOTES_FILE": "/tmp/notes.json"},
        kind="grok",
        window_class="kitty",
        root=tmp_path,
    ) is True
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"KBW_NOTES_FILE": "/tmp/notes.json"},
        kind="grok",
        window_class="kitty-acc-agent-grok",
        root=tmp_path,
    ) is False
    monkeypatch.setenv("TMUX", "/tmp/tmux-0/default,123,0")
    assert tracker_sessions.should_attach_in_new_terminal(root=tmp_path) is True
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"KBW_NOTES_FILE": "/tmp/notes.json"},
        kind="grok",
        window_class="kitty",
        root=tmp_path,
    ) is True


def test_transfer_receiver_uses_new_terminal_even_when_linked_to_notes(
    monkeypatch, tmp_path
):
    """A receiver needs its selected provider class, not the source menu window."""
    monkeypatch.delenv("TMUX", raising=False)

    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={
            "KBW_NOTES_FILE": "/tmp/notes.json",
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source",
        },
        root=tmp_path,
    ) is True


def test_wrap_launch_in_tmux_creates_session_and_attaches(monkeypatch, tmp_path):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    calls: list[list[str]] = []
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        calls.append(list(argv))
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)

    routed: list[str] = []
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, root=None, route_monitor=False: routed.append(session_id)
        or 0,
    )
    monkeypatch.setattr(tracker_sessions, "close_launching_kitty_window", lambda: False)

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="openrouter",
        project_path="/repo",
        project_name="repo",
        env={"ACC_FEATURE_KEY": "k1"},
        command=["openrouter", "fix", "tests"],
        summary="Fix tests",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(routed) == 1
    assert calls
    assert calls[0][:6] == ["tmux", "set-option", "-g", "history-limit", "2147483647", ";"]
    assert calls[0][6:9] == ["new-session", "-d", "-s"]
    assert calls[0][10:14] == ["-c", "/repo", "bash", "-lc"]
    shell_cmd = calls[0][14]
    assert "/bin/agent-command-center" in shell_cmd
    assert "session-exec" in shell_cmd
    assert "openrouter" in shell_cmd
    assert "exec bash -l" in shell_cmd
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert rows[0]["summary"] == "Fix tests"
    assert rows[0]["project_path"] == "/repo"


def test_transfer_wrap_registers_receiver_and_replaces_temporary_menu_window(
    monkeypatch, tmp_path
):
    """Transfer receivers get the normal ACC registry/title/terminal lifecycle."""
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    live_sessions: set[str] = set()
    attached: list[str] = []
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
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, **_kwargs: attached.append(session_id) or 0,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "close_launching_kitty_window",
        lambda: closed.append(True) or True,
    )
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Source task",
        tmux_name="acc-claude-source",
        session_id="source",
        root=tmp_path,
    )

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="codex",
        project_path="/repo/.worktrees/repo/repo_feat-transfer",
        project_name="repo",
        env={
            "ACC_FEATURE_KEY": "transfer-key",
            "ACC_MODEL_NAME": "GPT 5 point 6 Sol",
            "KBW_IN_PROGRESS_NOTE_ID": "note-42",
            "KBW_NOTES_FILE": "/tmp/notes.json",
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source",
        },
        command=[
            "codex",
            "-m",
            "gpt-6-astra",
            "-c",
            'model_reasoning_effort="medium"',
            "continue",
        ],
        summary="Continue transferred task",
        tracker_executable="/bin/agent-command-center",
        pre_launch_runtime_session_id="runtime-before",
        root=tmp_path,
    ) == 0

    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 2
    receiver = next(row for row in rows if row["kind"] == "codex")
    source = next(row for row in rows if row["kind"] == "claude")
    assert receiver["launch_env"]["ACC_MODEL_NAME"] == "GPT 5 point 6 Sol"
    assert receiver["session_tags"] == [tracker_sessions.TRANSFER_SESSION_TAG]
    assert source["session_tags"] == [
        tracker_sessions.TRANSFERRED_SOURCE_SESSION_TAG
    ]
    assert "Continue transferred task" in tracker_sessions.session_window_title(receiver)
    assert attached == [receiver["id"]]
    assert closed == [True]


def test_concurrent_claude_wraps_claim_distinct_runtime_ids_before_launch(
    monkeypatch, tmp_path
):
    """Same-project Claude launches must never race for the newest transcript.

    Parameters: monkeypatch - launch doubles; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}", file=sys.stderr)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    generated = iter(
        [
            UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
            UUID("11111111-1111-4111-8111-111111111111"),
            UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"),
            UUID("22222222-2222-4222-8222-222222222222"),
        ]
    )
    live_sessions: set[str] = set()
    launched: list[list[str]] = []
    captures: list[str] = []

    monkeypatch.setattr(tracker_sessions.uuid, "uuid4", lambda: next(generated))
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(
        tracker_sessions,
        "tmux_has_session",
        lambda name: name in live_sessions,
    )

    def fake_create(tmux_name, _project_path, inner_argv):
        """Record the simulated tmux session and its launch arguments.

        Parameters: tmux_name - pane session; _project_path - working directory; inner_argv - private command.
        Returns: zero on simulated creation.
        """
        print(f"tmux_name={tmux_name} _project_path={_project_path} inner_argv=<redacted command>", file=sys.stderr)
        live_sessions.add(tmux_name)
        launched.append(inner_argv)
        print(0, file=sys.stderr)
        return 0

    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", fake_create)
    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", lambda *_a, **_k: 0)
    monkeypatch.setattr(
        tracker_sessions,
        "spawn_detached_runtime_session_id_capture",
        lambda **kwargs: captures.append(kwargs["tmux_name"]),
    )

    common = {
        "kind": "claude",
        "project_path": "/repo",
        "project_name": "repo",
        "env": {},
        "tracker_executable": "/bin/agent-command-center",
        "root": tmp_path,
    }
    assert tracker_sessions.wrap_launch_in_tmux(
        command=["claude", "--model", "fable", "/goal first task"],
        summary="First task",
        **common,
    ) == 0
    assert tracker_sessions.wrap_launch_in_tmux(
        command=["claude", "--model", "fable", "/goal second task"],
        summary="Second task",
        **common,
    ) == 0

    rows = {row["summary"]: row for row in tracker_sessions.list_sessions(root=tmp_path)}
    assert rows["First task"]["runtime_session_id"] == (
        "11111111-1111-4111-8111-111111111111"
    )
    assert rows["Second task"]["runtime_session_id"] == (
        "22222222-2222-4222-8222-222222222222"
    )
    cases = (
        ("First task", "/goal first task"),
        ("Second task", "/goal second task"),
    )
    for summary, prompt in cases:
        command = rows[summary]["launch_command"]
        session_id_index = command.index("--session-id")
        assert command[session_id_index + 1] == rows[summary]["runtime_session_id"]
        assert session_id_index < command.index(prompt)
    assert len(launched) == 2
    assert captures == []
    print(None, file=sys.stderr)


def test_claude_restore_drops_creation_session_id_before_resume():
    """A deterministic fresh-session UUID must not conflict with ``--resume``."""
    runtime_id = "11111111-1111-4111-8111-111111111111"
    command = tracker_sessions.build_restore_command(
        {
            "kind": "claude",
            "launch_command": [
                "claude",
                "--model",
                "fable",
                "--session-id",
                runtime_id,
                "/goal first task",
            ],
        },
        runtime_session_id=runtime_id,
    )

    assert command == ["claude", "--model", "fable", "--resume", runtime_id]


def test_restore_keeps_assigned_claude_id_when_transcript_probe_lags(
    monkeypatch, tmp_path
):
    """A missing transcript must not redirect a deterministic row to a neighbor."""
    assigned = "11111111-1111-4111-8111-111111111111"
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="First task",
        tmux_name="acc-claude-first",
        session_id="first",
        launch_command=[
            "claude",
            "--session-id",
            assigned,
            "/goal first task",
        ],
        runtime_session_id=assigned,
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    launched: list[list[str]] = []
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(
        tracker_sessions,
        "create_tmux_agent_session",
        lambda _name, _path, argv: launched.append(argv) or 0,
    )

    assert tracker_sessions.restore_session(
        "first",
        root=tmp_path,
        runtime_id_resolver=lambda _entry: "22222222-2222-4222-8222-222222222222",
        runtime_id_validator=lambda _entry, _runtime_id: False,
    ) is True
    assert launched
    assert assigned in launched[0]
    assert "22222222-2222-4222-8222-222222222222" not in launched[0]


@pytest.mark.parametrize(
    "kind",
    ["codex", "claude", "qwen", "api", "grok", "openrouter", "nvidia", "opencode"],
)
def test_exec_agent_command_wraps_covered_kinds(monkeypatch, tmp_path, kind):
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_SESSIONS", "1")
    monkeypatch.delenv("ACC_SESSION_RUN", raising=False)
    wrapped: list[dict] = []

    def fake_wrap(**kwargs):
        wrapped.append(kwargs)
        return 0

    monkeypatch.setattr(tracker, "wrap_launch_in_tmux", fake_wrap)
    monkeypatch.setattr(tracker, "_exec_agent_command_impl", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not exec")))

    with pytest.raises(SystemExit) as exc:
        tracker.exec_agent_command(
            kind,
            "/repo",
            {"ACC_AGENT_PROJECT_NAME": "repo", "ACC_FEATURE_KEY": "k"},
            [tracker.AGENT_TYPES[kind]["command"], "do", "work"],
        )
    assert exc.value.code == 0
    assert wrapped[0]["kind"] == kind
    assert wrapped[0]["project_path"] == "/repo"


def test_exec_agent_command_wraps_grok_in_tmux_with_worktree(monkeypatch, tmp_path):
    """Grok (``ga``) enters the shared tmux/worktree launch path."""
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_SESSIONS", "1")
    monkeypatch.delenv("ACC_SESSION_RUN", raising=False)

    wrapped: list[dict] = []

    def fake_wrap(**kwargs):
        wrapped.append(kwargs)
        return 0

    log_messages: list[str] = []

    monkeypatch.setattr(tracker, "wrap_launch_in_tmux", fake_wrap)
    monkeypatch.setattr(tracker, "append_log", log_messages.append)

    with pytest.raises(SystemExit) as exc:
        tracker.exec_agent_command(
            "grok",
            "/repo",
            {"ACC_AGENT_PROJECT_NAME": "repo", "ACC_FEATURE_KEY": "k"},
            [tracker.AGENT_TYPES["grok"]["command"], "do", "work"],
        )
    assert exc.value.code == 0
    assert wrapped[0]["kind"] == "grok"
    assert wrapped[0]["project_path"] == "/repo"
    assert any(
        "grok launch wrapped in tmux" in message
        for message in log_messages
    )


def test_exec_agent_command_skips_wrap_when_session_run_active(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_SESSIONS", "1")
    monkeypatch.setenv("ACC_SESSION_RUN", "1")
    called = {"direct": False}

    def fake_direct(kind, project_path, env, command):
        called["direct"] = True

    monkeypatch.setattr(tracker, "_exec_agent_command_impl", fake_direct)
    monkeypatch.setattr(
        tracker,
        "wrap_launch_in_tmux",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("should not wrap")),
    )
    tracker.exec_agent_command("codex", "/repo", {}, ["codex", "hi"])
    assert called["direct"] is True


def test_transfer_receiver_wraps_when_source_session_marker_is_inherited(
    monkeypatch, tmp_path
):
    """Transfers always mint a new ACC tmux lifecycle from inside a source."""
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    # Phrase Automation's persistent process does not inherit ACC's optional
    # shell flag; transfer authorization itself must require the receiver tmux.
    monkeypatch.delenv("ACC_SESSIONS", raising=False)
    monkeypatch.setenv("ACC_SESSION_RUN", "1")
    wrapped: list[dict] = []
    logged: list[str] = []

    monkeypatch.setattr(
        tracker, "wrap_launch_in_tmux", lambda **kwargs: wrapped.append(kwargs) or 0
    )
    monkeypatch.setattr(tracker, "append_log", logged.append)
    monkeypatch.setattr(
        tracker,
        "_exec_agent_command_impl",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("transfer receiver bypassed tmux")
        ),
    )

    with pytest.raises(SystemExit) as exc:
        tracker.exec_agent_command(
            "codex",
            "/repo/.worktrees/repo/repo_feat-transfer",
            {
                "ACC_AGENT_PROJECT_NAME": "repo",
                "ACC_MODEL_NAME": "GPT 5 point 6 Sol",
                tracker.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source",
            },
            [
                "codex",
                "-m",
                "gpt-6-astra",
                "-c",
                'model_reasoning_effort="medium"',
                "continue",
            ],
        )

    assert exc.value.code == 0
    assert wrapped[0]["env"]["ACC_MODEL_NAME"] == "GPT 5 point 6 Sol"
    assert wrapped[0]["env"][tracker.ACC_TRANSFER_SOURCE_TMUX_ENV] == (
        "acc-claude-source"
    )
    assert any(
        "sessions_enabled=False inherited_session_run=True" in message
        for message in logged
    )


def test_normal_launch_still_skips_wrap_when_sessions_are_disabled(
    monkeypatch, tmp_path
):
    """The transfer exception must not enable tmux globally."""
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("ACC_SESSIONS", raising=False)
    monkeypatch.delenv("ACC_SESSION_RUN", raising=False)
    direct: list[list[str]] = []

    monkeypatch.setattr(
        tracker,
        "wrap_launch_in_tmux",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("normal launch unexpectedly entered tmux")
        ),
    )
    monkeypatch.setattr(
        tracker,
        "_exec_agent_command_impl",
        lambda _kind, _project, _env, command: direct.append(command),
    )

    tracker.exec_agent_command("codex", "/repo", {}, ["codex", "hello"])

    assert direct == [["codex", "hello"]]
