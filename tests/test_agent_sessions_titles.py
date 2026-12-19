"""test_agent_sessions checks: titles scenarios (split from tests/test_agent_sessions.py)."""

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


def test_session_window_title_reuses_kitty_description_and_worktree(monkeypatch):
    """Restored sessions keep the fresh-launch ``AI - worktree`` format."""
    calls: list[tuple[str, str, str | None]] = []

    def fake_title(
        prompt: str,
        project_path: str = "",
        worktree_path: str | None = None,
    ) -> str:
        calls.append((prompt, project_path, worktree_path))
        return "Fix login bug - agent_command_center-wt-title"

    monkeypatch.setattr(tracker_sessions, "build_window_title", fake_title)
    monkeypatch.setattr(
        tracker_sessions,
        "latest_worktree_for_kind",
        lambda kind, session_id, project_path, codex_home="": (
            "/repo/agent_command_center-wt-title"
        ),
    )

    title = tracker_sessions.session_window_title(
        {
            "summary": "Fix login bug",
            "project_name": "agent_command_center",
            "project_path": "/repo/agent_command_center",
            "kind": "codex",
            "runtime_session_id": "runtime-uuid",
        }
    )

    assert calls == [
        ("Fix login bug", "/repo/agent_command_center", "/repo/agent_command_center-wt-title")
    ]
    assert title == "Fix login bug - agent_command_center-wt-title"


def test_session_window_title_falls_back_to_launch_repo(monkeypatch):
    """Rows without a runtime id keep the launch repository (any kind)."""
    calls: list[tuple[str, str, str | None]] = []

    def fake_title(
        prompt: str,
        project_path: str = "",
        worktree_path: str | None = None,
    ) -> str:
        calls.append((prompt, project_path, worktree_path))
        return "Fix login bug - no worktree"

    monkeypatch.setattr(tracker_sessions, "build_window_title", fake_title)

    tracker_sessions.session_window_title(
        {
            "summary": "Fix login bug",
            "project_path": "/repo/agent_command_center",
            "kind": "claude",
        }
    )

    assert calls == [("Fix login bug", "/repo/agent_command_center", "/repo/agent_command_center")]


def test_session_window_title_resolves_grok_worktree(monkeypatch):
    """Grok sessions with a runtime id use transcript worktree resolution."""
    calls: list[tuple[str, str, str | None]] = []

    def fake_title(
        prompt: str,
        project_path: str = "",
        worktree_path: str | None = None,
    ) -> str:
        calls.append((prompt, project_path, worktree_path))
        return "Fix right arrow hold bug - phrase_automation - phrase_automation-wt-fix"

    monkeypatch.setattr(tracker_sessions, "build_window_title", fake_title)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _n: False)
    monkeypatch.setattr(
        tracker_sessions,
        "latest_worktree_for_kind",
        lambda kind, session_id, project_path, codex_home="": (
            "/repo/phrase_automation-wt-fix"
            if kind == "grok"
            else project_path
        ),
    )

    title = tracker_sessions.session_window_title(
        {
            "summary": "Fix right arrow hold bug",
            "project_path": "/repo/phrase_automation",
            "kind": "grok",
            "runtime_session_id": "grok-runtime",
            "tmux_name": "acc-grok-dead",
        }
    )

    assert calls == [
        (
            "Fix right arrow hold bug",
            "/repo/phrase_automation",
            "/repo/phrase_automation-wt-fix",
        )
    ]
    assert "phrase_automation-wt-fix" in title


def test_session_worktree_uses_transcript_when_live_pane_stays_at_main(monkeypatch):
    """A harness pinned to its launch cwd must not mask real tool worktree use."""
    transcript_worktree = (
        "/home/mk/projects/.worktrees/phrase_automation-wt-feat-real"
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _n: True)
    monkeypatch.setattr(
        tracker_sessions,
        "tmux_pane_cwd",
        lambda _n: "/home/mk/projects/phrase_automation",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "latest_worktree_for_kind",
        lambda *_a, **_k: transcript_worktree,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "linked_worktree_root",
        lambda path: transcript_worktree if path == transcript_worktree else "",
    )

    path = tracker_sessions._session_worktree_path(
        {
            "tmux_name": "acc-grok-live",
            "project_path": "/home/mk/projects/phrase_automation",
            "kind": "grok",
            "runtime_session_id": "runtime",
        }
    )
    assert path == transcript_worktree

    title = tracker_sessions.session_window_title(
        {
            "summary": "Show unpushed git commits",
            "project_path": "/home/mk/projects/phrase_automation",
            "kind": "grok",
            "runtime_session_id": "runtime",
            "tmux_name": "acc-grok-live",
        }
    )
    assert "phrase_automation-wt-feat-real" in title


def test_session_worktree_prefers_live_linked_pane_over_transcript(monkeypatch):
    """A pane launched in a linked worktree remains stronger than old transcript data."""
    live_worktree = "/repo/.worktrees/repo-wt-live"
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _n: True)
    monkeypatch.setattr(tracker_sessions, "tmux_pane_cwd", lambda _n: live_worktree)
    monkeypatch.setattr(
        tracker_sessions,
        "linked_worktree_root",
        lambda path: live_worktree if path == live_worktree else "",
        raising=False,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "latest_worktree_for_kind",
        lambda *_a, **_k: "/repo/.worktrees/repo-wt-old",
    )

    assert tracker_sessions._session_worktree_path(
        {
            "tmux_name": "acc-codex-live",
            "project_path": "/repo/main",
            "kind": "codex",
            "runtime_session_id": "runtime",
        }
    ) == live_worktree


def test_rescan_live_session_titles_rewrites_bare_ai_only_summary():
    """Image1/5 style AI-only titles are rewritten to the full three segments."""
    writes: list[tuple[str, str]] = []
    entries = [
        {
            "id": "sess-bare",
            "kind": "grok",
            "tmux_name": "acc-grok-bare",
            "summary": "Fix Add worktree title opening",
            "project_path": "/home/mk/projects/phrase_automation",
            "runtime_session_id": "",
        },
        {
            "id": "sess-ok",
            "kind": "codex",
            "tmux_name": "acc-codex-ok",
            "summary": "Project Note Generator",
            "project_path": "/home/mk/projects/phrase_automation",
            "runtime_session_id": "",
        },
    ]
    # Bare AI-only title on the failing session; full title already on the good one.
    current = {
        "acc-grok-bare": "Fix Add worktree title opening",
        "acc-codex-ok": tracker_sessions.session_window_title(entries[1]),
    }

    updated = tracker_sessions.rescan_live_session_titles(
        list_entries=lambda: entries,
        is_live=lambda name: name in current,
        read_title=lambda name: current.get(name, ""),
        write_title=lambda name, title: writes.append((name, title))
        or current.__setitem__(name, title),
    )

    assert updated == 1
    bare_writes = [title for name, title in writes if name == "acc-grok-bare"]
    assert bare_writes
    desired = bare_writes[0]
    assert desired.startswith("Fix Add worktree title opening - ")
    assert desired.count(" - ") >= 1
    # Second pass: still re-asserts write path, but counts no "change".
    writes.clear()
    assert (
        tracker_sessions.rescan_live_session_titles(
            list_entries=lambda: entries,
            is_live=lambda name: name in current,
            read_title=lambda name: current.get(name, ""),
            write_title=lambda name, title: writes.append((name, title)),
        )
        == 0
    )
    # Outer surface must still be reasserted even when tmux already matches.
    assert any(name == "acc-grok-bare" for name, _title in writes)


def test_rescan_live_session_titles_updates_when_worktree_moves(monkeypatch):
    """After a worktree appears, rescan must add the worktree basename (Image3/4)."""
    writes: list[str] = []
    entry = {
        "id": "sess-wt",
        "kind": "codex",
        "tmux_name": "acc-codex-wt",
        "summary": "Auto schedule rate limited instances",
        "project_path": "/home/mk/projects/phrase_automation",
        "runtime_session_id": "runtime-1",
    }
    worktree = {
        "path": "/home/mk/projects/phrase_automation",
    }

    def fake_kind(kind, session_id, project_path, codex_home=""):
        return worktree["path"]

    monkeypatch.setattr(tracker_sessions, "latest_worktree_for_kind", fake_kind)
    current = {
        "acc-codex-wt": tracker_sessions.session_window_title(entry),
    }
    # Simulate the agent entering a linked worktree mid-task.
    worktree["path"] = (
        "/home/mk/projects/phrase_automation-wt-feat-ratelimit-autoschedule"
    )

    updated = tracker_sessions.rescan_live_session_titles(
        list_entries=lambda: [entry],
        is_live=lambda name: True,
        read_title=lambda name: current["acc-codex-wt"],
        write_title=lambda name, title: writes.append(title)
        or current.__setitem__(name, title),
    )

    assert updated == 1
    assert writes[-1].endswith("phrase_automation-wt-feat-ratelimit-autoschedule")
    assert "Auto schedule rate limited instances" in writes[-1]


def test_rescan_default_write_path_is_apply_session_window_title(monkeypatch):
    """Shipped rescan must use apply_session_window_title (tmux + outer Kitty)."""
    calls: list[tuple[str, str]] = []
    entry = {
        "id": "sess-outer",
        "kind": "grok",
        "tmux_name": "acc-grok-outer",
        "summary": "Fix right arrow hold bug",
        "project_path": "/home/mk/projects/phrase_automation",
    }
    monkeypatch.setattr(
        tracker_sessions,
        "apply_session_window_title",
        lambda name, title: calls.append((name, title)),
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: True)
    monkeypatch.setattr(
        tracker_sessions,
        "current_tmux_window_name",
        lambda name: "Fix right arrow hold bug",
    )

    updated = tracker_sessions.rescan_live_session_titles(
        list_entries=lambda: [entry],
    )

    assert updated == 1
    assert calls and calls[0][0] == "acc-grok-outer"
    assert calls[0][1].count(" - ") >= 1
    assert "·" not in calls[0][1]


def test_apply_session_window_title_updates_outer_kitty(monkeypatch):
    """Outer Kitty remote-control must receive the three-segment title."""
    kitty_cmds: list[list[str]] = []
    monkeypatch.setattr(tracker_sessions, "set_tmux_window_title", lambda *_a, **_k: None)
    monkeypatch.setattr(
        tracker_sessions,
        "_tmux_clients_for_session",
        lambda _name: [(4242, "/dev/pts/9")],
    )
    monkeypatch.setattr(
        tracker_sessions,
        "_environ_from_pid",
        lambda _pid: {
            "KITTY_WINDOW_ID": "7",
            "KITTY_LISTEN_ON": "unix:@acc-test-kitty",
        },
    )
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/kitty")

    class _Result:
        returncode = 0

    def fake_run(command, **_kwargs):
        kitty_cmds.append(list(command))
        return _Result()

    ok = tracker_sessions._set_kitty_title_for_client(
        4242,
        "/dev/pts/9",
        "Fix window hotkeys - installation_scripts-wt-hotkeys",
        run_kitty=fake_run,
    )
    assert ok is True
    assert kitty_cmds
    joined = " ".join(kitty_cmds[0])
    assert "kitten" in kitty_cmds[0]
    assert "kitty_session_title.py" in joined
    assert "id:7" in kitty_cmds[0]
    assert any(
        "Fix window hotkeys - installation_scripts-wt-hotkeys" in cmd
        for cmd in kitty_cmds
        for cmd in [cmd]
    )
    assert any("--to" in cmd and "unix:@acc-test-kitty" in cmd for cmd in kitty_cmds)
    assert all("·" not in " ".join(cmd) for cmd in kitty_cmds)


def test_attach_in_new_terminal_uses_summary_title(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        summary="Title summary",
        tmux_name="acc-grok-title01",
        session_id="title01",
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        tracker_sessions,
        "ensure_session_live",
        lambda session_id, root=None, **kwargs: tracker_sessions.get_session(session_id, root=root),
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)

    def fake_spawn(
        shell_command,
        *,
        title="",
        kind="",
        project_path="",
        launch_env=None,
    ):
        """Capture the terminal launch context without opening a window."""
        captured["command"] = shell_command
        captured["title"] = title
        captured["kind"] = kind
        captured["project_path"] = project_path
        captured["launch_env"] = launch_env
        return 0

    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", fake_spawn)

    assert (
        tracker_sessions.attach_session_in_new_terminal(
            "title01",
            root=tmp_path,
            route_monitor=True,
        )
        == 0
    )
    assert "Title summary" in captured["title"]
    assert "rename-window" in captured["command"]
    assert captured["kind"] == "grok"
    assert captured["project_path"] == "/repo"
    assert captured["launch_env"] == {
        "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"
    }


def test_session_exec_strips_double_dash_before_agent_command(monkeypatch):
    tracker = load_tracker_module()
    captured: dict[str, list[str]] = {}

    def fake_impl(kind, project_path, env, command):
        captured["command"] = command
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "_exec_agent_command_impl", fake_impl)
    args = tracker.parse_args(
        [
            "session-exec",
            "--kind",
            "codex",
            "--project",
            "/repo",
            "--env-json",
            "{}",
            "--",
            "codex",
            "fix",
            "bug",
        ]
    )
    with pytest.raises(SystemExit):
        tracker.cmd_session_exec(args)
    assert captured["command"] == ["codex", "fix", "bug"]


def test_attach_new_terminal_schedules_title_reassert(monkeypatch, tmp_path):
    """New Kitty attach must schedule deferred title reassert (agent overwrites)."""
    scheduled: list[str] = []
    entry = {
        "id": "new-sess",
        "tmux_name": "acc-grok-new",
        "summary": "Brand new task",
        "project_path": "/home/mk/projects/phrase_automation",
        "kind": "grok",
        "runtime_session_id": "",
    }
    monkeypatch.setattr(
        tracker_sessions,
        "ensure_session_live",
        lambda session_id, root=None, **kwargs: entry,
    )
    monkeypatch.setattr(tracker_sessions, "touch_last_opened", lambda *a, **k: None)
    monkeypatch.setattr(
        tracker_sessions,
        "session_window_title",
        lambda e: "Brand new task - phrase_automation - no worktree",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "spawn_terminal_with_command",
        lambda cmd, title="", kind="": 0,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "spawn_detached_title_reassert",
        lambda sid, **k: scheduled.append(sid),
    )

    rc = tracker_sessions.attach_session_in_new_terminal("new-sess", root=tmp_path)
    assert rc == 0
    assert scheduled == ["new-sess"]


def test_reassert_session_title_applies_full_title(monkeypatch):
    """CLI reassert path must call apply_session_window_title with composed title."""
    applied: list[tuple[str, str]] = []
    monkeypatch.setattr(
        tracker_sessions,
        "get_session",
        lambda sid, root=None: {
            "id": sid,
            "tmux_name": "acc-grok-x",
            "summary": "Task",
            "project_path": "/home/mk/projects/phrase_automation",
        },
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda n: True)
    monkeypatch.setattr(
        tracker_sessions,
        "session_window_title",
        lambda e: "Task - phrase_automation - no worktree",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "apply_session_window_title",
        lambda name, title: applied.append((name, title)),
    )
    assert tracker_sessions.reassert_session_title("sid-1") == 0
    assert applied == [("acc-grok-x", "Task - phrase_automation - no worktree")]
