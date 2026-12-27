"""test_agent_sessions checks: transfer_batch scenarios (split from tests/test_agent_sessions.py)."""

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


def test_stopped_codex_batch_sources_use_published_phase_and_pinned_secondary_account(monkeypatch):
    """A stopped label alone never selects primary, stale, or transferred windows."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "tmux_has_session", lambda name: name != "dead")
    rows = [
        {"id": name, "tmux_name": name, "kind": kind,
         "launch_env": {"ACC_CODEX_INSTANCE": pin}, "session_tags": tags}
        for name, kind, pin, tags in [
            ("chosen", "codex", "2", []), ("primary", "codex", "1", []),
            ("running", "codex", "2", []), ("other", "claude", "2", []),
            ("dead", "codex", "2", []), ("done", "codex", "2", ["trasfered"]),
        ]
    ]
    by_tmux = {
        row["tmux_name"]: {
            "phase": "RUNNING" if row["id"] == "running" else "STOPPED",
            "kind": row["kind"], "codex_instance": row["launch_env"]["ACC_CODEX_INSTANCE"],
        }
        for row in rows
    }
    assert [row["id"] for row in tracker._stopped_secondary_codex_sources(
        {"by_tmux": by_tmux}, rows
    )] == ["chosen"]


def test_stopped_codex_batch_uses_existing_transfer_command_without_closing_picker(monkeypatch):
    """One selected destination is forwarded to every eligible source."""
    tracker = load_tracker_module()
    sources = [
        {"id": "first", "tmux_name": "acc-codex-first", "launch_env": {"ACC_CODEX_INSTANCE": "2"}},
        {"id": "second", "tmux_name": "acc-codex-second", "launch_env": {"ACC_CODEX_INSTANCE": "3"}},
    ]
    monkeypatch.setattr(tracker, "_current_stopped_secondary_codex_sources", lambda: sources)
    monkeypatch.setattr(tracker, "_transfer_codex_instance_options", lambda **_kwargs: [("CX1 — primary — logged in", 1, True)])
    monkeypatch.setattr(tracker, "select_codex_transfer_destination", lambda options, count: 1)
    monkeypatch.setattr(tracker, "resolve_instance", lambda instance: {"id": instance})
    monkeypatch.setattr(tracker.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setenv("KITTY_WINDOW_ID", "picker-window")
    calls = []
    receivers = []
    launched_together = threading.Barrier(2)

    monkeypatch.setattr(tracker, "list_sessions", lambda: receivers)
    monkeypatch.setattr(tracker, "tmux_has_session", lambda _name: True)
    focused = []
    monkeypatch.setattr(tracker, "focus_attached_session_window", lambda session_id: focused.append(session_id) or True)

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        launched_together.wait(timeout=2)
        source = next(row for row in sources if row["id"] == argv[3])
        receivers.append({
            "id": f"receiver-{source['id']}",
            "tmux_name": f"acc-codex-receiver-{source['id']}",
            "launch_env": {
                "ACC_TRANSFER_SOURCE_TMUX": source["tmux_name"],
                "ACC_CODEX_INSTANCE": "1",
            },
        })
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tracker.subprocess, "run", run)
    assert tracker.cmd_transfer_stopped(tracker.parse_args(["transfer-stopped"])) == 0
    assert {call[0][3] for call in calls} == {"first", "second"}
    assert all(call[0][-2:] == ["--codex-instance", "1"] for call in calls)
    assert all("KITTY_WINDOW_ID" not in call[1]["env"] for call in calls)
    assert focused == ["receiver-second"]


def test_stopped_codex_batch_reports_missing_receiver(monkeypatch, capsys):
    """A successful child exit cannot hide a missing destination window."""
    tracker = load_tracker_module()
    source = {"id": "source", "tmux_name": "acc-codex-source", "launch_env": {"ACC_CODEX_INSTANCE": "2"}}
    monkeypatch.setattr(tracker, "_current_stopped_secondary_codex_sources", lambda: [source])
    monkeypatch.setattr(tracker, "_transfer_codex_instance_options", lambda **_kwargs: [("CX3", 3, True)])
    monkeypatch.setattr(tracker, "select_codex_transfer_destination", lambda *_args: 3)
    monkeypatch.setattr(tracker, "resolve_instance", lambda instance: {"id": instance})
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "tmux_has_session", lambda _name: False)
    notices = []
    monkeypatch.setattr(tracker, "notify_message", lambda message, **kwargs: notices.append((message, kwargs)))
    monkeypatch.setattr(tracker.subprocess, "run", lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr(tracker.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    assert tracker.cmd_transfer_stopped(tracker.parse_args(["transfer-stopped"])) == 1
    assert "receiver window did not start" in capsys.readouterr().err
    assert notices == [("Transferred 0 window(s) to CX3; 1 failed.", {"error": True})]


def test_stopped_codex_batch_refuses_usage_limited_destination(monkeypatch, capsys):
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "_current_stopped_secondary_codex_sources", lambda: [{"id": "old"}])
    monkeypatch.setattr(tracker, "_transfer_codex_instance_options", lambda **_kw: [("CX1", 1, True)])
    monkeypatch.setattr(tracker, "select_codex_transfer_destination", lambda *_args: 1)
    monkeypatch.setattr(tracker, "resolve_instance", lambda n: {"id": n})
    monkeypatch.setattr(tracker, "_codex_destination_usage_limited", lambda _n: True)
    monkeypatch.setattr(tracker.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(tracker.subprocess, "run", lambda *_a, **_k: pytest.fail("launched blocked account"))
    assert tracker.cmd_transfer_stopped(tracker.parse_args(["transfer-stopped"])) == 1
    assert "no source windows were changed" in capsys.readouterr().err


def test_destination_limit_probe_checks_only_selected_live_codex_account(monkeypatch):
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "list_sessions", lambda: [
        {"id": "other", "tmux_name": "other", "kind": "codex", "launch_env": {"ACC_CODEX_INSTANCE": "2"}},
        {"id": "selected", "tmux_name": "selected", "kind": "codex", "launch_env": {"ACC_CODEX_INSTANCE": "1"}},
    ])
    monkeypatch.setattr(tracker, "tmux_has_session", lambda _name: True)
    checked = []
    monkeypatch.setattr(tracker, "transfer_receiver_health", lambda session_id, **_kw: checked.append(session_id) or "usage_limited")
    assert tracker._codex_destination_usage_limited(1)
    assert checked == ["selected"]


def test_failed_transfer_restores_source_note_and_eligibility(tmp_path):
    """A blocked receiver cannot own the note or close its source later."""
    note_key = tracker_sessions.KBW_IN_PROGRESS_NOTE_ID_ENV
    file_key = tracker_sessions.KBW_NOTES_FILE_ENV
    source_key = tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"]["old"] = {
            "id": "old", "tmux_name": "acc-codex-old",
            "launch_env": {}, "session_tags": ["trasfered", "other"],
        }
        data["sessions"]["new"] = {
            "id": "new", "tmux_name": "acc-codex-new",
            "launch_env": {source_key: "acc-codex-old", note_key: "note-1", file_key: "/notes.json"},
        }
    assert tracker_sessions.restore_failed_transfer_source("new", root=tmp_path)
    old = tracker_sessions.get_session("old", root=tmp_path)
    new = tracker_sessions.get_session("new", root=tmp_path)
    assert old["launch_env"][note_key] == "note-1"
    assert old["launch_env"][file_key] == "/notes.json"
    assert old["session_tags"] == ["other"]
    assert source_key not in new["launch_env"]
    assert note_key not in new["launch_env"]


def test_transfer_receiver_health_rejects_usage_limit(tmp_path, monkeypatch):
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"]["receiver"] = {"id": "receiver", "tmux_name": "acc-codex-new"}
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _name: [(123, "/dev/pts/1")])
    monkeypatch.setattr(tracker_sessions.subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess([], 0, "Usage limit reached\nResuming in 4d", ""))
    assert tracker_sessions.transfer_receiver_health("receiver", root=tmp_path, wait_seconds=0) == "usage_limited"


def test_transfer_does_not_retarget_note_when_receiver_is_usage_limited(tmp_path, monkeypatch, capsys):
    """The public transfer command restores the source after a blocked launch."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "resolve_transfer_session", lambda _ref: {
        "tmux_name": "acc-codex-old", "transfer_worktree": str(tmp_path),
        "launch_env": {
            "KBW_IN_PROGRESS_NOTE_ID": "note-1",
            "KBW_NOTES_FILE": "/notes.json",
        },
    })
    monkeypatch.setattr(tracker, "prepare_transfer_plan", lambda **_kw: (
        argparse.Namespace(dry_run=False, prompt="continue", worktree=str(tmp_path),
                           harness="ca", kind="codex", note_id="note-1",
                           notes_file="/notes.json", effort="high", model=None), ""
    ))
    monkeypatch.setattr(tracker, "resolve_instance", lambda n: {"id": n})
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *_a, **_k: "title")
    monkeypatch.setattr(tracker, "launch_agent", lambda *_a, **_k: (_ for _ in ()).throw(SystemExit(0)))
    reads = iter([[], [{"id": "new", "launch_env": {"ACC_TRANSFER_SOURCE_TMUX": "acc-codex-old"}}]])
    monkeypatch.setattr(tracker, "list_sessions", lambda: next(reads))
    monkeypatch.setattr(tracker, "transfer_receiver_health", lambda _id: "usage_limited")
    restored = []
    monkeypatch.setattr(tracker, "restore_failed_transfer_source", lambda session_id: restored.append(session_id))
    monkeypatch.setattr(tracker, "mark_phrase_automation_note_transferred", lambda *_a, **_k: pytest.fail("note retargeted"))
    monkeypatch.chdir(tmp_path)
    args = argparse.Namespace(source_session="old", worktree="", session_id="", prompt="",
                              harness="ca", codex_instance=1, note_id="", notes_file="",
                              note_text="", model="", effort="", compact=False,
                              dry_run=False, copy_only=False)
    assert tracker.cmd_transfer(args) == 1
    assert restored == ["new"]
    assert "usage limited" in capsys.readouterr().err


def test_batch_transfer_focuses_receiving_tmux_client_window(monkeypatch):
    """Focus follows the receiver's WINDOWID even if the picker is elsewhere."""
    monkeypatch.setattr(tracker_sessions, "get_session", lambda _session_id, root=None: {"tmux_name": "acc-codex-receiver"})
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _name: [(1234, "/dev/pts/42")])
    monkeypatch.setattr(tracker_sessions, "_environ_from_pid", lambda _pid: {"WINDOWID": "136314891"})
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/xdotool")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tracker_sessions.subprocess, "run", run)
    assert tracker_sessions.focus_attached_session_window("receiver")
    assert calls == [["/usr/bin/xdotool", "windowactivate", "--sync", "136314891"]]


def test_stopped_codex_batch_does_not_open_menu_when_no_sources(monkeypatch):
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "_current_stopped_secondary_codex_sources", lambda: [])
    monkeypatch.setattr(tracker, "spawn_terminal_with_command", lambda *a, **k: pytest.fail("unexpected popup"))
    monkeypatch.setattr(tracker.sys, "stdin", type("NonTTY", (), {"isatty": lambda self: False})())
    notices = []
    monkeypatch.setattr(tracker, "notify_message", lambda message, **kwargs: notices.append((message, kwargs)))
    assert tracker.cmd_transfer_stopped(tracker.parse_args(["transfer-stopped"])) == 0
    assert notices == [("No live STOPPED Codex windows on secondary accounts.", {})]


def test_stopped_codex_batch_destination_picker_uses_arrow_and_enter(monkeypatch, capsys):
    """The popup selects its CX destination before launching any transfers."""
    monkeypatch.setattr(tracker_sessions.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    keys = iter(["\x1b[B", "\n"])
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))
    assert tracker_sessions.select_codex_transfer_destination(
        [("CX1 — primary", 1, True), ("CX2 — secondary", 2, False)], 3
    ) == 2
    assert "3 STOPPED Codex window(s)" in capsys.readouterr().out


def test_stopped_batch_and_individual_transfer_share_account_list_layout(monkeypatch, capsys):
    """Both public pickers show the same selected CX row and account order."""
    accounts = [("CX1 — primary", 1, True), ("CX2 — secondary", 2, False)]
    monkeypatch.setattr(tracker_sessions.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())

    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: "\x1b")
    assert tracker_sessions.select_codex_transfer_destination(accounts, 3) is None
    batch_frame = capsys.readouterr().out.split("\033[2J\033[H")[1]

    keys = iter(["\n", "\x1b", "\x1b"])
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))
    assert tracker_sessions.select_transfer_agent_interactive(
        "source-id", [("Codex", "ca")],
        lambda *_args: pytest.fail("cancelled menu launched a transfer"),
        codex_instances=accounts,
    ) == 0
    individual_frames = capsys.readouterr().out.split("\033[2J\033[H")
    individual_account_frame = individual_frames[2]

    account_rows = "> CX1 — primary\n  CX2 — secondary\n"
    assert account_rows in batch_frame
    assert account_rows in individual_account_frame
    assert "Transfer 3 STOPPED Codex window(s) to account" in batch_frame
    assert "Extra instructions: █" in individual_account_frame


def test_transfer_picker_consumes_complete_mouse_report_before_escape(monkeypatch):
    """A terminal mouse event must not leave coordinates in the next key read."""
    master, slave = pty.openpty()
    try:
        with os.fdopen(os.dup(slave), "rb", buffering=0) as input_stream:
            monkeypatch.setattr(tracker_sessions.sys, "stdin", input_stream)

            def send_keys():
                time.sleep(0.02)
                os.write(master, b"\x1b[<35;72;44M")
                time.sleep(0.12)
                os.write(master, b"\x1b")

            writer = threading.Thread(target=send_keys)
            writer.start()
            try:
                assert tracker_sessions._read_key() == "\x1b[<35;72;44M"
                assert tracker_sessions._read_key() == "\x1b"
            finally:
                writer.join(timeout=2)
    finally:
        os.close(master)
        os.close(slave)


def test_transfer_picker_exits_when_tty_input_closes(monkeypatch):
    """A closed terminal should not redraw the caret forever."""
    monkeypatch.setattr(tracker_sessions.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    reads = iter(["", "should not read again"])
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(reads))
    assert tracker_sessions.select_codex_transfer_destination([("CX2", 2, True)], 1) is None


def test_batch_picker_ignores_mouse_report_then_esc_cancels(monkeypatch):
    """The account popup remains cancellable after stray SGR mouse input."""
    master, slave = pty.openpty()
    try:
        with os.fdopen(os.dup(slave), "rb", buffering=0) as input_stream:
            monkeypatch.setattr(tracker_sessions.sys, "stdin", input_stream)

            def send_keys():
                time.sleep(0.02)
                os.write(master, b"\x1b[<35;72;44M")
                time.sleep(0.12)
                os.write(master, b"\x1b")

            writer = threading.Thread(target=send_keys)
            writer.start()
            try:
                assert tracker_sessions.select_codex_transfer_destination(
                    [("CX2", 2, True)], 1
                ) is None
            finally:
                writer.join(timeout=2)
    finally:
        os.close(master)
        os.close(slave)


def test_stopped_codex_batch_rejects_stale_status(monkeypatch):
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_status_snapshot", lambda: {
        "updated_at": "2020-01-01T00:00:00+00:00", "by_tmux": {"x": {"phase": "STOPPED"}},
    })
    monkeypatch.setattr(tracker, "list_sessions", lambda: pytest.fail("stale status cannot select sources"))
    assert tracker._current_stopped_secondary_codex_sources() == []


def test_stopped_batch_rechecks_registry_after_picker(monkeypatch, capsys):
    """Leave disappeared sources and windows now on the destination untouched.
    Parameters: monkeypatch - isolate picker and registry; capsys - capture transfer summary.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    tracker = load_tracker_module()
    before = [{"id": "gone"}, {"id": "moved"}]
    after = [{"id": "moved", "launch_env": {"ACC_CODEX_INSTANCE": "1"}}]
    snapshots = iter([before, after])
    monkeypatch.setattr(tracker, "_current_stopped_secondary_codex_sources", lambda: next(snapshots))
    monkeypatch.setattr(tracker, "_transfer_codex_instance_options", lambda **kw: [("CX1", 1, True)])
    monkeypatch.setattr(tracker, "select_codex_transfer_destination", lambda *_args: 1)
    monkeypatch.setattr(tracker, "resolve_instance", lambda n: {"id": n})
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected launch"))
    assert tracker.cmd_transfer_stopped(tracker.parse_args(["transfer-stopped"])) == 0
    assert "Started 0 Codex transfer(s) on CX1; 0 failed." in capsys.readouterr().out
    print(None)
