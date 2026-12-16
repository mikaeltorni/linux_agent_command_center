#!/usr/bin/env python3
"""Tests for agent tmux session registry, launch wrap, and session list."""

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


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"
SCRATCH = Path("/tmp/grok-goal-692d68001551/implementer")


def load_tracker_module():
    """Import the executable tracker script for direct helper testing."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_sessions", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_sessions", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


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
    note_key = tracker_sessions.PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV
    file_key = tracker_sessions.PHRASE_AUTOMATION_NOTES_FILE_ENV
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
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-1",
            "PHRASE_AUTOMATION_NOTES_FILE": "/notes.json",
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


def test_prompt_history_title_selects_only_matching_registered_session(monkeypatch):
    """The desktop bridge must never pick another session by recency."""
    tracker = load_tracker_module()
    chosen = {"id": "chosen", "summary": "Chosen", "copy_prompt": "one"}
    seen = []
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", lambda title: chosen if title == "exact title" else None)
    turns = [{"role": "user", "text": "one"}, {"role": "agent", "text": "done"}]
    monkeypatch.setattr(tracker, "discussion_for_session", lambda entry: seen.append(entry["id"]) or turns)
    monkeypatch.setattr(tracker, "show_prompt_history_popup", lambda title, prompts: seen.append((title, prompts)) or 0)

    assert tracker.cmd_prompt_history(argparse.Namespace(title="exact title", session_id="")) == 0
    assert seen == ["chosen", ("Prompt history — Chosen", turns)]
    assert tracker.cmd_prompt_history(argparse.Namespace(title="different title", session_id="")) == 2
    assert len(seen) == 2


def test_prompt_history_without_flags_uses_callers_tmux_session(monkeypatch):
    """The command typed in an ACC console must use that pane's registry row."""
    tracker = load_tracker_module()
    chosen = {"id": "caller", "summary": "Caller"}
    seen = []
    monkeypatch.setattr(tracker, "current_tmux_session_name", lambda: "acc-codex-caller")
    monkeypatch.setattr(tracker, "get_session_by_tmux_name", lambda name: chosen if name == "acc-codex-caller" else None)
    monkeypatch.setattr(tracker, "discussion_for_session", lambda entry: seen.append(entry["id"]) or [{"role": "user", "text": "hello"}])
    monkeypatch.setattr(tracker, "show_prompt_history_popup", lambda *_args: 0)

    assert tracker.cmd_prompt_history(argparse.Namespace(title="", session_id="")) == 0
    assert seen == ["caller"]


def test_prompt_history_json_emits_exact_title_scoped_prompts(monkeypatch, capsys):
    """The overlay bridge receives data without starting a second GUI."""
    tracker = load_tracker_module()
    chosen = {"id": "chosen", "summary": "Popup"}
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title",
                        lambda title: chosen if title == "exact title" else None)
    monkeypatch.setattr(tracker, "prompts_for_session",
                        lambda _entry: ["/goal one", "further\ntext"])
    monkeypatch.setattr(tracker, "discussion_for_session",
                        lambda _entry: [{"role": "user", "text": "/goal one"},
                                        {"role": "agent", "text": "Done"}])
    monkeypatch.setattr(tracker, "show_prompt_history_popup",
                        lambda *_args: pytest.fail("JSON mode opened a window"))

    assert tracker.cmd_prompt_history(argparse.Namespace(
        title="exact title", session_id="", json=True)) == 0
    assert json.loads(capsys.readouterr().out) == {
        "title": "Prompt history — Popup", "prompts": ["/goal one", "further\ntext"],
        "turns": [{"role": "user", "text": "/goal one"},
                  {"role": "agent", "text": "Done"}]}


def test_sessions_enabled_respects_env(monkeypatch):
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS", raising=False)
    assert tracker_sessions.sessions_enabled() is False
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    assert tracker_sessions.sessions_enabled() is True


def test_restore_on_boot_disabled_by_default(monkeypatch):
    """Verify that an unset boot preference disables pane recovery.

    Parameters: monkeypatch - isolated boot preference.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", raising=False)
    assert tracker_sessions.restore_on_boot_enabled() is False
    print(None)


def test_restore_on_boot_honors_explicit_enable(monkeypatch):
    """Check that an explicit opt-in enables pane recovery.

    Parameters: monkeypatch - isolated boot preference.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "1")
    assert tracker_sessions.restore_on_boot_enabled() is True
    print(None)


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
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
        kind="codex",
        window_class="kitty-agent-ca",
        root=tmp_path,
    ) is False
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
        kind="grok",
        window_class="kitty",
        root=tmp_path,
    ) is True
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
        kind="grok",
        window_class="kitty-acc-agent-grok",
        root=tmp_path,
    ) is False
    monkeypatch.setenv("TMUX", "/tmp/tmux-0/default,123,0")
    assert tracker_sessions.should_attach_in_new_terminal(root=tmp_path) is True
    assert tracker_sessions.should_attach_in_new_terminal(
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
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
            "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source",
        },
        root=tmp_path,
    ) is True


def test_record_list_and_touch_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/tmp/demo",
        project_name="demo",
        summary="Fix parser bug",
        tmux_name="acc-codex-deadbeef",
        session_id="deadbeefcafebabe",
        root=tmp_path,
    )
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Fix parser bug"
    assert rows[0]["project_path"] == "/tmp/demo"
    touched = tracker_sessions.touch_last_opened(entry["id"], root=tmp_path)
    assert touched is not None
    assert touched["last_opened_at"] >= entry["last_opened_at"]


def test_record_session_persists_original_prompt_for_focused_copy(tmp_path):
    """Wrapped sessions retain the clean prompt used by the copy hotkey."""
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/tmp/demo",
        project_name="demo",
        summary="Fix parser bug",
        tmux_name="acc-codex-promptcopy",
        copy_prompt="/goal fix the parser in Cursor",
        root=tmp_path,
    )

    assert entry["copy_prompt"] == "/goal fix the parser in Cursor"
    assert tracker_sessions.list_sessions(root=tmp_path)[0]["copy_prompt"] == entry[
        "copy_prompt"
    ]


def test_resolve_summary_label_uses_feature_cache(tmp_path, monkeypatch):
    """Use cached labels and a neutral fallback.

    Parameters: tmp_path - isolated state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    label_path = tracker_sessions._feature_label_path(tmp_path, "/repo", "launch-1")
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("Summarized task", encoding="utf-8")
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="launch-1",
        raw_prompt="ignored now",
        root=tmp_path,
    ) == "Summarized task"
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="raw prompt text",
        root=tmp_path,
    ) == "Task"
    print(None)


def test_session_summary_label_does_not_expire_with_project_cache(tmp_path, monkeypatch):
    """A keyed session keeps the title chosen when that session was created."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    project = "/repo"
    session_path = tracker_sessions._feature_label_path(
        tmp_path, project, "long-running-session"
    )
    project_path = tracker_sessions._feature_label_path(tmp_path, project)
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text("Initialization title", encoding="utf-8")
    project_path.write_text("Legacy project title", encoding="utf-8")
    expired = time.time() - tracker_sessions.FEATURE_LABEL_TTL_SECONDS - 1
    os.utime(session_path, (expired, expired))
    os.utime(project_path, (expired, expired))

    assert tracker_sessions.read_feature_label(
        project, "long-running-session", root=tmp_path
    ) == "Initialization title"
    assert tracker_sessions.read_feature_label(project, root=tmp_path) == ""


def test_resolve_summary_label_strips_goal_prefix_and_never_uses_raw_marker(
    tmp_path, monkeypatch
):
    """Keep prompts out of the summary when the cache is empty.

    Parameters: tmp_path - isolated state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="/goal fix console title",
        root=tmp_path,
    ) == "Task"
    plain = tracker_sessions.resolve_summary_label(
        "/repo",
        "grok",
        feature_key="",
        raw_prompt="plain task without goal",
        root=tmp_path,
    )
    assert plain == "Task"
    assert not plain.startswith("RAW:")
    assert not plain.startswith("/goal")
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="",
        root=tmp_path,
    ) == "Task"
    print(None)


def test_format_plain_row_contains_required_fields():
    row = tracker_sessions.format_plain_row(
        {
            "summary": "Add sessions",
            "project_path": "/home/user/proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "grok",
            "tmux_name": "acc-grok-abc",
            "id": "abc123",
        }
    )
    assert "Add sessions" in row
    assert "/home/user/proj" in row
    assert "2026-07-08T12:00:00+00:00" in row


def test_transfer_receiver_gets_reserved_session_tag_and_browser_badge(tmp_path):
    """Receiving sessions are durably and visibly identifiable as transfers."""
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Continue migration",
        tmux_name="acc-codex-receiver-tag",
        session_id="receiver-tag",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source"
        },
        root=tmp_path,
    )

    assert entry["session_tags"] == [tracker_sessions.TRANSFER_SESSION_TAG]
    assert "[#context-transfer]" in tracker_sessions.format_display_row(entry)


def test_mark_transfer_source_session_adds_reserved_tag_idempotently(tmp_path):
    """A transferred source keeps its prior tags and gains one reserved marker."""
    source = tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Original task",
        tmux_name="acc-claude-source-tag",
        session_id="source-tag",
        root=tmp_path,
    )
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"][source["id"]]["session_tags"] = ["existing"]

    assert tracker_sessions.mark_transfer_source_session(
        "acc-claude-source-tag", root=tmp_path
    )
    assert tracker_sessions.mark_transfer_source_session(
        "acc-claude-source-tag", root=tmp_path
    )

    updated = tracker_sessions.get_session(source["id"], root=tmp_path)
    assert updated is not None
    assert updated["session_tags"] == [
        "existing",
        tracker_sessions.TRANSFERRED_SOURCE_SESSION_TAG,
    ]
    assert "[#trasfered]" in tracker_sessions.format_display_row(updated)


def test_normal_session_has_no_transfer_session_tag(tmp_path):
    """Only actual receiver launches receive the reserved transfer marker."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Normal task",
        tmux_name="acc-claude-normal-tag",
        session_id="normal-tag",
        root=tmp_path,
    )

    assert entry["session_tags"] == []
    assert "context-transfer" not in tracker_sessions.format_display_row(entry)


def test_wrap_launch_in_tmux_creates_session_and_attaches(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
        env={"CODEX_AGENT_FEATURE_KEY": "k1"},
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
            "CODEX_AGENT_FEATURE_KEY": "transfer-key",
            "CODEX_AGENT_MODEL_NAME": "GPT 5 point 6 Sol",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-42",
            "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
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
    assert receiver["launch_env"]["CODEX_AGENT_MODEL_NAME"] == "GPT 5 point 6 Sol"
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
    """Same-project Claude launches must never race for the newest transcript."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
        live_sessions.add(tmux_name)
        launched.append(inner_argv)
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSION_RUN", raising=False)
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
            {"CODEX_AGENT_PROJECT_NAME": "repo", "CODEX_AGENT_FEATURE_KEY": "k"},
            [tracker.AGENT_TYPES[kind]["command"], "do", "work"],
        )
    assert exc.value.code == 0
    assert wrapped[0]["kind"] == kind
    assert wrapped[0]["project_path"] == "/repo"

def test_exec_agent_command_wraps_grok_in_tmux_with_worktree(monkeypatch, tmp_path):
    """Grok (``ga``) enters the shared tmux/worktree launch path."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSION_RUN", raising=False)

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
            {"CODEX_AGENT_PROJECT_NAME": "repo", "CODEX_AGENT_FEATURE_KEY": "k"},
            [tracker.AGENT_TYPES["grok"]["command"], "do", "work"],
        )
    assert exc.value.code == 0
    assert wrapped[0]["kind"] == "grok"
    assert wrapped[0]["project_path"] == "/repo"
    assert any(
        "grok launch wrapped in tmux" in message
        for message in log_messages
    )


@pytest.mark.parametrize(
    "kind",
    ["codex", "qwen", "api", "claude", "cline", "grok", "openrouter", "nvidia", "opencode"],
)
def test_raw_launch_routes_a_native_wrapper_through_tmux(monkeypatch, tmp_path, kind):
    """Raw provider commands use the same tmux path as ACC front-ends."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    captured: dict[str, object] = {}

    def fake_exec(kind, project_path, env, command):
        captured.update(kind=kind, project_path=project_path, env=env, command=command)
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec)

    with pytest.raises(SystemExit) as exc:
        tracker.cmd_raw_launch(
            argparse.Namespace(
                kind=kind,
                command=["--", f"/home/test/.local/bin/{kind}", "--model", "selected"],
            )
        )

    assert exc.value.code == 0
    assert captured["kind"] == kind
    assert captured["project_path"] == "/repo"
    assert captured["command"] == [f"/home/test/.local/bin/{kind}", "--model", "selected"]
    env = captured["env"]
    assert isinstance(env, dict)
    assert env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert env["CODEX_AGENT_PROJECT_PATH"] == "/repo"


@pytest.mark.parametrize("prompt_args", [("fix", "the", "bug"), ()])
def test_raw_codex_default_launch_uses_luna_for_selected_account(
    monkeypatch, tmp_path, prompt_args
):
    """Use the default Codex model and dotted label on a raw launch.

    Parameters: monkeypatch - substitute the launch environment; tmp_path - isolated tracker state;
        prompt_args - prompt words passed to Codex.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} prompt_args={prompt_args}")
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *_args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(
        tracker,
        "timer_for_kind",
        lambda *_args, **_kwargs: pytest.fail(
            "the pinned default model does not depend on rate-limit state"
        ),
    )
    captured = {}
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: captured.update(
            kind=kind, path=path, env=env, command=command
        ),
    )

    result = tracker.cmd_raw_launch(
        argparse.Namespace(
            kind="codex",
            command=["--", "/home/test/.local/bin/codex", *prompt_args],
        )
    )

    assert result == 127
    assert captured["command"] == [
        "/home/test/.local/bin/codex",
        "-m",
        tracker.CODEX_DEFAULT_MODEL,
        *prompt_args,
    ]
    assert captured["env"]["CODEX_AGENT_MODEL_NAME"] == "GPT 6.3 Astra"
    assert captured["env"][tracker.ACC_CODEX_INSTANCE_ENV] == "3"
    print(None)


def test_raw_codex_explicit_model_skips_rate_limit_fallback(monkeypatch, tmp_path):
    """A raw Codex model selection remains byte-for-byte intact."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *_args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(
        tracker,
        "timer_for_kind",
        lambda *_args, **_kwargs: pytest.fail("explicit model must skip fallback lookup"),
    )
    captured = {}
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: captured.update(command=command),
    )

    command = ["/home/test/.local/bin/codex", "--model", "gpt-6-astra", "fix", "the", "bug"]
    result = tracker.cmd_raw_launch(
        argparse.Namespace(kind="codex", command=["--", *command])
    )

    assert result == 127
    assert captured["command"] == command


@pytest.mark.parametrize("flag", ["--help", "-h", "--version", "-V"])
def test_raw_launch_executes_informational_probes_without_lifecycle(monkeypatch, flag):
    """Help/version probes never become tracked agent sessions or TTS events."""
    tracker = load_tracker_module()
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        tracker,
        "resolve_project_root",
        lambda *_args: (_ for _ in ()).throw(AssertionError("probe resolved a project")),
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda *_args: (_ for _ in ()).throw(AssertionError("probe entered agent lifecycle")),
    )

    def fake_execvpe(executable, command, env):
        captured.update(executable=executable, command=command, env=env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker.os, "execvpe", fake_execvpe)

    with pytest.raises(SystemExit) as exc:
        tracker.cmd_raw_launch(
            argparse.Namespace(
                kind="codex",
                command=["--", "/home/test/.local/bin/codex", flag],
            )
        )

    assert exc.value.code == 0
    assert captured["executable"] == "/home/test/.local/bin/codex"
    assert captured["command"] == ["/home/test/.local/bin/codex", flag]
    env = captured["env"]
    assert isinstance(env, dict)
    assert env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert env["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert env["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"


def _raw_launch_outcome(monkeypatch, kind: str, argv: list[str]) -> dict:
    """Run ``raw-launch`` and report whether it wrapped or executed directly.

    Parameters: monkeypatch - pytest patcher; kind - ACC agent kind; argv -
        native arguments after the executable.
    Returns: ``{"route": "direct"|"wrapped", "command": [...], "env": {...}}``.
    """
    print(f"monkeypatch={monkeypatch} kind={kind} argv={argv}")
    tracker = load_tracker_module()
    outcome: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})

    def fake_wrap(_kind, _path, env, command):
        """Record a tracked tmux/terminal launch.

        Parameters: _kind - agent kind; _path - project; env - launch env;
            command - native argv.
        Returns: None; exits like the real exec.
        """
        print(f"command={command}")
        outcome.update(route="wrapped", command=command, env=env)
        raise SystemExit(0)

    def fake_execvpe(_executable, command, env):
        """Record a direct native exec.

        Parameters: _executable - program; command - argv; env - environment.
        Returns: None; exits like the real exec.
        """
        print(f"command={command}")
        outcome.update(route="direct", command=command, env=env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "exec_agent_command", fake_wrap)
    monkeypatch.setattr(tracker.os, "execvpe", fake_execvpe)
    executable = f"/home/test/.local/bin/{kind}"
    with pytest.raises(SystemExit):
        tracker.cmd_raw_launch(argparse.Namespace(kind=kind, command=["--", executable, *argv]))
    print(outcome)
    return outcome


@pytest.mark.parametrize("kind", ["codex", "qwen", "openrouter", "nvidia", "api"])
@pytest.mark.parametrize(
    "argv",
    [
        ["plugin", "list", "--json"],
        ["plugin", "remove", "x@personal", "--json"],
        ["login"],
        ["login", "status"],
        ["logout"],
        ["mcp", "list"],
        ["exec", "summarize the repo"],
        ["e", "summarize"],
        ["review"],
        ["completion", "bash"],
        ["features", "list"],
        ["doctor"],
        ["apply"],
        ["app-server"],
        ["-c", 'model="gpt-6-luna"', "plugin", "list", "--json"],
        ["-m", "gpt-6-luna", "exec", "hi"],
        ["--config=model=x", "mcp", "list"],
        ["--yolo", "-C", "/repo", "login", "status"],
    ],
)
def test_raw_launch_runs_noninteractive_codex_subcommands_directly(monkeypatch, kind, argv):
    """Headless Codex subcommands never become tracked terminal sessions.

    The setup installer calls ``codex plugin list --json`` once per Codex
    home; wrapping each one opened a Kitty agent window per call.

    Parameters: monkeypatch - pytest patcher; kind - Codex-family kind;
        argv - native arguments after the executable.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} kind={kind} argv={argv}")
    outcome = _raw_launch_outcome(monkeypatch, kind, argv)
    assert outcome["route"] == "direct"
    assert outcome["command"] == [f"/home/test/.local/bin/{kind}", *argv]
    assert outcome["env"]["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert outcome["env"]["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert outcome["env"]["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
    print(None)


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["fix", "the", "bug"],
        ["plugin list"],
        ["--", "plugin", "list"],
        ["resume", "--last"],
        ["fork"],
        ["agents"],
        ["cloud"],
        ["-m", "gpt-6-luna", "resume"],
        ["--model", "gpt-6-luna", "explain", "login", "flow"],
    ],
)
def test_raw_launch_still_wraps_interactive_codex_sessions(monkeypatch, argv):
    """Prompts, resume, fork and other TUIs keep the tracked tmux launch.

    Parameters: monkeypatch - pytest patcher; argv - native arguments.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} argv={argv}")
    outcome = _raw_launch_outcome(monkeypatch, "codex", argv)
    assert outcome["route"] == "wrapped"
    assert outcome["command"][0] == "/home/test/.local/bin/codex"
    assert outcome["command"][-len(argv):] == argv if argv else True
    print(None)


@pytest.mark.parametrize("kind", ["claude", "grok", "cline", "opencode"])
def test_raw_launch_subcommand_bypass_is_codex_family_only(monkeypatch, kind):
    """Other runtimes keep their existing raw-launch routing.

    Parameters: monkeypatch - pytest patcher; kind - non-Codex agent kind.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} kind={kind}")
    outcome = _raw_launch_outcome(monkeypatch, kind, ["exec", "hello"])
    assert outcome["route"] == "wrapped"
    print(None)


def test_informational_probe_detection_stops_at_literal_argument_separator():
    """A prompt that literally contains ``--help`` remains a real agent turn."""
    tracker = load_tracker_module()

    assert tracker._is_informational_agent_command(["codex", "exec", "--help"])
    assert not tracker._is_informational_agent_command(
        ["codex", "exec", "--", "--help"]
    )


def test_direct_provider_wrappers_delegate_to_raw_launch():
    """Every ACC-owned direct provider wrapper uses the shared tmux dispatcher."""
    wrappers = {
        "lib/codex_wrapper.sh": "codex",
        "lib/qwen_codex.sh": "qwen",
        "lib/openrouter_codex.sh": "openrouter",
        "lib/nvidia_codex.sh": "nvidia",
        "lib/grok_wrapper.sh": "grok",
    }
    for relative_path, kind in wrappers.items():
        source = (ROOT / relative_path).read_text(encoding="utf-8")
        assert f"raw-launch --kind {kind}" in source
        assert "AGENT_COMMAND_CENTER_SESSION_RUN" in source
        assert "AGENT_COMMAND_CENTER_RAW_LAUNCH" in source
        assert "acc_informational_probe" in source
        assert "ATTS_SUPPRESS_ANNOUNCEMENTS" in source


def test_generated_wrappers_honor_untracked_informational_reentry():
    """Re-executed wrappers cannot recreate lifecycle events for a probe."""
    codex = (ROOT / "lib/codex_wrapper.sh").read_text(encoding="utf-8")
    qwen = (ROOT / "lib/qwen_codex.sh").read_text(encoding="utf-8")

    assert "tracking_active=0" in codex
    assert 'if [ "\\$tracking_active" = 1 ]' in codex
    qwen_start = qwen.split("start_agent_tracking() {", 1)[1].split("\n}", 1)[0]
    assert "CODEX_AGENT_SKIP_TRACKER" in qwen_start


def test_codex_probe_inside_agent_reenters_dispatcher_without_tracking(tmp_path):
    """An install probe inherited from a live agent cannot announce a fake turn."""
    home = tmp_path / "home"
    bin_dir = home / ".local/bin"
    raw_dir = home / ".local/share/linux_codex_claude_code_setup/npm/bin"
    bin_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)
    dispatch_log = tmp_path / "dispatch.log"
    tracker_log = tmp_path / "tracker.log"
    raw_log = tmp_path / "raw.log"

    (raw_dir / "codex").write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s|%s|%s\\n' \"$CODEX_AGENT_SKIP_TRACKER\" \"$ATTS_SUPPRESS_ANNOUNCEMENTS\" \"$*\" > {raw_log}\n",
        encoding="utf-8",
    )
    (raw_dir / "codex").chmod(0o755)
    (bin_dir / "codex-agent-tracker").write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {tracker_log}\n",
        encoding="utf-8",
    )
    (bin_dir / "codex-agent-tracker").chmod(0o755)
    (bin_dir / "agent-command-center").write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$*\" > {dispatch_log}\n"
        "while [ \"$1\" != -- ]; do shift; done\n"
        "shift\n"
        "export AGENT_COMMAND_CENTER_RAW_LAUNCH=1 CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1\n"
        "exec \"$@\"\n",
        encoding="utf-8",
    )
    (bin_dir / "agent-command-center").chmod(0o755)

    install = subprocess.run(
        [
            "bash",
            "-c",
            'set -e; run_as_target() { "$@"; }; msg() { :; }; '
            'source "$1/lib/codex_wrapper.sh"; install_tracking_codex_wrapper',
            "install-probe-test",
            str(ROOT),
        ],
        cwd=ROOT,
        env={**os.environ, "HOME": str(home), "TARGET_HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stderr

    probe = subprocess.run(
        [str(bin_dir / "codex"), "--version"],
        env={
            **os.environ,
            "HOME": str(home),
            "AGENT_COMMAND_CENTER_SESSION_RUN": "1",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert probe.returncode == 0, probe.stderr
    assert "raw-launch --kind codex" in dispatch_log.read_text(encoding="utf-8")
    assert raw_log.read_text(encoding="utf-8").strip() == "1|1|--version"
    assert not tracker_log.exists()


def test_raw_launch_rejects_an_empty_native_command(capsys):
    """Raw-launch reports a useful error instead of attempting an empty exec."""
    tracker = load_tracker_module()

    assert tracker.cmd_raw_launch(argparse.Namespace(kind="codex", command=["--"])) == 2
    assert "raw-launch requires an agent command" in capsys.readouterr().err


def test_exec_agent_command_skips_wrap_when_session_run_active(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    # Phrase Automation's persistent process does not inherit ACC's optional
    # shell flag; transfer authorization itself must require the receiver tmux.
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS", raising=False)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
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
                "CODEX_AGENT_PROJECT_NAME": "repo",
                "CODEX_AGENT_MODEL_NAME": "GPT 5 point 6 Sol",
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
    assert wrapped[0]["env"]["CODEX_AGENT_MODEL_NAME"] == "GPT 5 point 6 Sol"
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS", raising=False)
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSION_RUN", raising=False)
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


def test_sessions_list_plain_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/seed/repo",
        project_name="repo",
        summary="Seed summary label",
        tmux_name="acc-grok-seed0001",
        session_id="seed0001",
        root=tmp_path,
    )
    env = os.environ.copy()
    env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(TRACKER_PATH), "sessions", "list", "--plain"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0
    assert "Seed summary label" in result.stdout
    assert "/seed/repo" in result.stdout
    assert "2026" in result.stdout


def test_installer_registers_default_on_agent_sessions_component():
    components = (ROOT / "installer" / "components.sh").read_text(encoding="utf-8")
    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"agent_sessions|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "agent_sessions"
    assert fields[2] == "on"
    assert fields[3] == "configure_agent_sessions"


def test_installer_wires_super_s_hotkey():
    source = (ROOT / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert "<Super>s" in source
    assert "custom-keybindings" in source
    assert "acc-agent-sessions" in source
    assert "acc-session-worktrees" in source
    assert "sessions worktrees --gui" in source
    assert "AGENT_COMMAND_CENTER_SESSIONS=1" in source
    assert "/bin/bash" in source
    assert "acc_sessions_ensure_gui_env" in source


def test_browse_uses_zenity_overlay_without_tty(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DISPLAY", ":0")
    rows = [
        {
            "id": "sess1",
            "summary": "Overlay task",
            "project_path": "/proj",
            "project_name": "proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "codex",
            "tmux_name": "acc-codex-sess1",
        }
    ]
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "pick_session_zenity", lambda _rows: "sess1")
    attached: list[str] = []
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, root=None: attached.append(session_id) or 0,
    )
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: False)

    assert tracker_sessions.browse_sessions_interactive(rows) == 0
    assert attached == ["sess1"]


def test_terminal_browser_transfers_highlighted_session(monkeypatch, capsys):
    """Pressing t hands the highlighted ACC row to the transfer callback."""
    rows = [
        {
            "id": "sess1",
            "summary": "Source task",
            "project_path": "/proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "claude",
            "tmux_name": "acc-claude-sess1",
        }
    ]
    keys = iter(["t"])
    transferred: list[str] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    assert tracker_sessions.browse_sessions_interactive(
        rows,
        transfer_fn=lambda session_id: transferred.append(session_id) or 0,
    ) == 0
    assert transferred == ["sess1"]
    assert "t transfer" in capsys.readouterr().out


def test_transfer_agent_menu_types_prompt_and_uses_only_vertical_selection(
    monkeypatch, capsys
):
    """Up/Down pick a harness while Left/Right edit the free-text prompt."""
    keys = iter(["a", "b", "\x1b[D", "x", "2", "\x1b[B", "\x1b[D", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        )
        or 0,
    )

    assert result == 0
    assert launched == [("source-id", "cca", "ax2b", None, None, None)]
    rendered = capsys.readouterr().out
    assert "Up/Down agent" in rendered
    assert "Left/Right edit" in rendered


def test_transfer_agent_menu_selects_registered_codex_instance(monkeypatch, capsys):
    """Codex transfers add a vertical CX stage without stealing prompt input."""
    keys = iter(["n", "\n", "\x1b[B", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[
            ("CX1 — primary", 1, True),
            ("CX2 — work", 2, False),
        ],
    )

    assert result == 0
    assert launched == [("source-id", "ca", "xn", 2, None, None)]
    rendered = capsys.readouterr().out
    assert "Choose Codex account" in rendered
    assert "CX1 — primary" in rendered
    assert "CX2 — work" in rendered


def test_transfer_agent_menu_selects_model_after_codex_instance(monkeypatch, capsys):
    """The receiver model is a vertical stage after the optional CX stage."""
    keys = iter(["\n", "\n", "\x1b[B", "q", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca"), ("Claude Code", "cca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[("CX1 — primary", 1, True)],
        models_by_harness={
            "ca": [
                ("GPT-6 Astra", "gpt-6-astra", True),
                ("GPT-5.5", "gpt-5.5", False),
            ]
        },
    )

    assert result == 0
    assert launched == [
        ("source-id", "ca", "xq", 1, "gpt-5.5", None)
    ]
    rendered = capsys.readouterr().out
    assert "Choose receiver model" in rendered
    assert "GPT-6 Astra" in rendered
    assert "GPT-5.5" in rendered


def test_transfer_agent_menu_selects_reasoning_after_model(monkeypatch, capsys):
    """Reasoning is selected vertically while typing still edits the prompt."""
    keys = iter(["\n", "\n", "\n", "\x1b[B", "r", "\x1b[D", "x", "\n"])
    launched: list[
        tuple[str, str, str, int | None, str | None, str | None]
    ] = []
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: next(keys))

    result = tracker_sessions.select_transfer_agent_interactive(
        "source-id",
        [("Codex", "ca")],
        lambda source, harness, prompt, instance, model, effort: launched.append(
            (source, harness, prompt, instance, model, effort)
        ) or 0,
        codex_instances=[("CX1 — primary", 1, True)],
        models_by_harness={
            "ca": [("GPT-6 Astra", "gpt-6-astra", True)]
        },
        efforts_for_selection=lambda harness, model: [
            ("High", "high", True),
            ("Max", "max", False),
            ("Ultra", "ultra", False),
        ],
    )

    assert result == 0
    assert launched == [
        ("source-id", "ca", "xr", 1, "gpt-6-astra", "max")
    ]
    rendered = capsys.readouterr().out
    assert "Choose reasoning effort" in rendered
    assert "High" in rendered
    assert "Max" in rendered
    assert "Ultra" in rendered


def test_transfer_agent_menu_escape_cancels(monkeypatch):
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker_sessions, "_read_key", lambda: "\x1b")
    assert tracker_sessions.select_transfer_agent_interactive(
        "source-id", [("Codex", "ca")], lambda *_args: 99
    ) == 0


def test_resolve_transfer_session_accepts_registry_id_and_tmux_name(
    monkeypatch, tmp_path
):
    """The source picker may pass either stable ACC id or tmux session name."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Continue provider switch",
        tmux_name="acc-claude-source",
        session_id="source-id",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "_session_worktree_path",
        lambda selected: str(tmp_path / "existing-worktree"),
    )

    by_id = tracker_sessions.resolve_transfer_session("source-id", root=tmp_path)
    by_tmux = tracker_sessions.resolve_transfer_session(
        "acc-claude-source", root=tmp_path
    )

    assert by_id is not None
    assert by_tmux is not None
    assert by_id["id"] == entry["id"]
    assert by_tmux["tmux_name"] == "acc-claude-source"
    assert by_id["transfer_worktree"] == str(tmp_path / "existing-worktree")


def test_resolve_transfer_session_by_window_title_uses_published_title(
    monkeypatch, tmp_path
):
    """The global hotkey can resolve the ACC row behind a focused Kitty title."""
    entry = tracker_sessions.record_session(
        kind="claude",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Continue provider switch",
        tmux_name="acc-claude-title",
        session_id="title-id",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "session_window_title",
        lambda selected: "Continue provider switch - transfer branch",
    )
    monkeypatch.setattr(
        tracker_sessions,
        "_session_worktree_path",
        lambda selected: str(tmp_path / "existing-worktree"),
    )

    resolved = tracker_sessions.resolve_transfer_session_by_window_title(
        "Continue provider switch - transfer branch", root=tmp_path
    )

    assert resolved is not None
    assert resolved["id"] == entry["id"]
    assert resolved["transfer_worktree"] == str(tmp_path / "existing-worktree")
    assert tracker_sessions.resolve_transfer_session_by_window_title(
        "Unrelated terminal", root=tmp_path
    ) is None


def test_resolve_transfer_session_by_window_title_accepts_published_truncation(
    monkeypatch, tmp_path
):
    """Initial and reasserted ACC title lengths both resolve to the same row."""
    tracker_sessions.record_session(
        kind="codex",
        project_path=str(tmp_path),
        project_name="demo",
        summary="Long transfer",
        tmux_name="acc-codex-long-title",
        session_id="long-title-id",
        root=tmp_path,
    )
    composed = "Long transfer - " + "A" * 240
    monkeypatch.setattr(
        tracker_sessions, "session_window_title", lambda _entry: composed
    )

    initial = tracker_sessions._sanitize_window_title(composed, max_length=200)
    reasserted = tracker_sessions._sanitize_window_title(composed)

    assert tracker_sessions.resolve_transfer_session_by_window_title(
        initial, root=tmp_path
    )["id"] == "long-title-id"
    assert tracker_sessions.resolve_transfer_session_by_window_title(
        reasserted, root=tmp_path
    )["id"] == "long-title-id"


def test_record_session_stores_launch_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Task",
        tmux_name="acc-codex-abc",
        session_id="abc",
        launch_env={"CODEX_AGENT_FEATURE_KEY": "k1"},
        launch_command=["codex", "fix"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    assert entry["launch_command"] == ["codex", "fix"]
    assert entry["tracker_executable"] == "/bin/agent-command-center"
    stored = tracker_sessions.get_session("abc", root=tmp_path)
    assert stored is not None
    assert stored["launch_env"]["CODEX_AGENT_FEATURE_KEY"] == "k1"


def test_record_session_reassigns_phrase_automation_note_link(tmp_path, monkeypatch):
    """A replacement launch owns the direct note link exclusively."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo/old",
        project_name="old",
        summary="Old task",
        tmux_name="acc-codex-old",
        session_id="old",
        launch_env={
            "CODEX_AGENT_FEATURE_KEY": "feature-old",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-shared",
            "PHRASE_AUTOMATION_NOTES_FILE": "/notes/shared.json",
            "PRESERVE_UNKNOWN": "yes",
        },
        root=tmp_path,
    )

    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo/new",
        project_name="new",
        summary="New task",
        tmux_name="acc-codex-new",
        session_id="new",
        launch_env={
            "CODEX_AGENT_FEATURE_KEY": "feature-new",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-shared",
            "PHRASE_AUTOMATION_NOTES_FILE": "/notes/shared.json",
        },
        root=tmp_path,
    )

    old = tracker_sessions.get_session("old", root=tmp_path)
    new = tracker_sessions.get_session("new", root=tmp_path)

    assert old is not None
    assert old["launch_env"] == {
        "CODEX_AGENT_FEATURE_KEY": "feature-old",
        "PRESERVE_UNKNOWN": "yes",
    }
    assert new is not None
    assert (
        new["launch_env"]["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"]
        == "note-shared"
    )


def test_build_restore_command_uses_resume_not_initial_prompt():
    entry = {
        "kind": "grok",
        "launch_command": [
            "/bin/grok",
            "--permission-mode",
            "bypassPermissions",
            "/goal Fix the original bug now",
        ],
        "runtime_session_id": "019f43ba-b518-76e1-8e18-42818648729e",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == ["/bin/grok", "--permission-mode", "bypassPermissions", "--resume", "019f43ba-b518-76e1-8e18-42818648729e"]
    assert "Fix the original bug now" not in command
    assert "/goal" not in command


def test_build_restore_command_opencode_uses_session_id():
    entry = {
        "kind": "opencode",
        "launch_command": [
            "/bin/opencode",
            "--auto",
            "--model",
            "opencode-go/glm-5.2",
            "--prompt",
            "/goal hello",
        ],
        "runtime_session_id": "ses_0bc28e602ffe74NFmTrvalD9xd",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == [
        "/bin/opencode",
        "--auto",
        "--model",
        "opencode-go/glm-5.2",
        "--session",
        "ses_0bc28e602ffe74NFmTrvalD9xd",
    ]
    assert "/goal hello" not in command


def test_should_accept_runtime_session_id_rejects_claimed_and_existing_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        summary="First grok",
        tmux_name="acc-grok-first0001",
        session_id="first0001",
        launch_command=["grok"],
        runtime_session_id="runtime-a",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    second = {
        "kind": "grok",
        "id": "second0001",
        "project_path": "/repo",
        "pre_launch_runtime_session_id": "runtime-old",
        "runtime_session_id": "runtime-b",
    }
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-old", root=tmp_path) is False
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-a", root=tmp_path) is False
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-b", root=tmp_path) is True
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-c", root=tmp_path) is False
    fresh = {
        "kind": "grok",
        "id": "third0001",
        "project_path": "/repo",
        "pre_launch_runtime_session_id": "runtime-old",
        "runtime_session_id": "",
    }
    assert tracker_sessions.should_accept_runtime_session_id(fresh, "runtime-c", root=tmp_path) is True


def test_build_restore_command_codex_style_resume():
    entry = {
        "kind": "codex",
        "launch_command": ["/bin/codex", "--yolo", "/goal hello world"],
        "runtime_session_id": "sess-uuid-123",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == ["/bin/codex", "--yolo", "resume", "sess-uuid-123"]


def test_record_observed_gpt6_repairs_codex_restore_command_without_model_flag(
    tmp_path, monkeypatch
):
    """A pane-observed GPT-6 model becomes part of future session restores."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Model restore",
        tmux_name="acc-codex-model01",
        session_id="model01",
        launch_command=[
            "/bin/codex",
            "--yolo",
            '-c',
            'model_reasoning_effort="high"',
            "/goal original prompt",
        ],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-codex-model01", "gpt-6-astra", root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == "gpt-6-astra"
    assert updated["launch_command"] == [
        "/bin/codex",
        "--yolo",
        "-c",
        'model_reasoning_effort="high"',
        "-m",
        "gpt-6-astra",
        "/goal original prompt",
    ]
    assert tracker_sessions.build_restore_command(
        updated, runtime_session_id="runtime-1"
    ) == [
        "/bin/codex",
        "--yolo",
        "-c",
        'model_reasoning_effort="high"',
        "-m",
        "gpt-6-astra",
        "resume",
        "runtime-1",
    ]


def test_record_observed_codex_display_name_uses_model_id(tmp_path, monkeypatch):
    """A pane's display label must never become the Codex API model ID."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Display model restore",
        tmux_name="acc-codex-display01",
        session_id="display01",
        launch_command=["/bin/codex", "-m", "gpt-6-astra", "/goal first turn"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-codex-display01", "GPT-6-Sol", root=tmp_path
    )

    assert updated["observed_model"] == "gpt-6.1-sol"
    assert updated["launch_command"] == [
        "/bin/codex", "-m", "gpt-6.1-sol", "/goal first turn"
    ]
    assert tracker_sessions.build_restore_command(
        updated, runtime_session_id="runtime-1"
    ) == ["/bin/codex", "-m", "gpt-6.1-sol", "resume", "runtime-1"]


def test_restore_repairs_legacy_codex_display_name_without_registry_rewrite():
    """Existing sessions with bad saved labels resume with the model ID."""
    entry = {
        "kind": "codex",
        "launch_command": [
            "/bin/codex", "-m", "GPT-6-Sol", "/goal first turn"
        ],
        "observed_model": "GPT-6-Sol",
    }

    assert tracker_sessions.build_restore_command(
        entry, runtime_session_id="runtime-2"
    ) == ["/bin/codex", "-m", "gpt-6.1-sol", "resume", "runtime-2"]
    assert entry["launch_command"][2] == "GPT-6-Sol"


def test_record_observed_model_replaces_stale_claude_model_flag(tmp_path, monkeypatch):
    """A user model switch is reflected in Claude's next restore command."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Claude model restore",
        tmux_name="acc-claude-model01",
        session_id="claude-model01",
        launch_command=[
            "/bin/claude",
            "--model",
            "fable[1m]",
            "--effort",
            "low",
            "/goal original prompt",
        ],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-claude-model01", "opus[1m]", root=tmp_path
    )

    assert updated is not None
    assert updated["launch_command"][1:4] == ["--model", "opus[1m]", "--effort"]


def test_record_observed_model_keeps_model_flag_for_opencode(tmp_path, monkeypatch):
    """opencode is a non-codex CLI whose wrapper does not inject a model itself."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="opencode",
        project_path="/repo",
        project_name="repo",
        summary="opencode model restore",
        tmux_name="acc-opencode-model01",
        session_id="opencode-model01",
        launch_command=["/bin/opencode", "--auto", "--prompt", "/goal prompt"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.record_observed_model(
        "acc-opencode-model01", "opencode-go/glm-5.2", root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == "opencode-go/glm-5.2"
    assert "--model" not in updated["launch_command"]
    assert '"opencode-go/glm-5.2"' in updated["launch_env"]["OPENCODE_CONFIG_CONTENT"]
    command = tracker_sessions.build_restore_command(
        updated, runtime_session_id="opencode-runtime"
    )
    assert "--model" not in command
    assert "--session" in command

    # Non-provider status labels like "Build" or "Plan" must never overwrite OpenCode model state.
    rejected = tracker_sessions.record_observed_model(
        "acc-opencode-model01", "Build", root=tmp_path
    )
    assert rejected is None
    saved = tracker_sessions.get_session("opencode-model01", root=tmp_path)
    assert saved is not None
    assert saved["observed_model"] == "opencode-go/glm-5.2"
    assert '"opencode-go/glm-5.2"' in saved["launch_env"]["OPENCODE_CONFIG_CONTENT"]


@pytest.mark.parametrize(
    "kind,launcher,model",
    [
        ("openrouter", "/bin/openrouter", "stealth/ox-alpha"),
        ("nvidia", "/bin/nvidia", "deepseek-ai/deepseek-v4-pro"),
        ("qwen", "/bin/qwen", "qwen3-coder"),
        ("api", "/bin/api", "gpt-6-astra"),
    ],
)
def test_launcher_managed_kinds_do_not_duplicate_model_on_restore(
    tmp_path, monkeypatch, kind, launcher, model
):
    """openrouter/nvidia/qwen/api wrappers inject ``-m`` themselves.

    Their resume argv must never carry a model flag, or the underlying ``codex``
    CLI sees ``--model`` twice and aborts with exit code 2. The observed model is
    still recorded on the entry (so the UI can show it) but not baked into argv.
    """
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind=kind,
        project_path="/repo",
        project_name="repo",
        summary=f"{kind} model restore",
        tmux_name=f"acc-{kind}-model01",
        session_id=f"{kind}-model01",
        launch_command=[launcher, "-c", 'model_reasoning_effort="high"', "/goal prompt"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.record_observed_model(
        f"acc-{kind}-model01", model, root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == model
    # The launch argv is left untouched: no model flag is inserted.
    assert "-m" not in updated["launch_command"]
    assert "--model" not in updated["launch_command"]
    command = tracker_sessions.build_restore_command(
        updated, runtime_session_id=f"{kind}-runtime"
    )
    assert "-m" not in command
    assert "--model" not in command
    assert command[0] == launcher
    assert command[-2:] == ["resume", f"{kind}-runtime"]


def test_launcher_managed_kind_strips_pre_existing_model_flag(tmp_path):
    """Legacy registry rows already carry a baked-in ``-m`` from the old bug.

    build_restore_command must strip it at read time so those sessions reopen
    without a duplicated ``--model`` — no destructive registry rewrite required.
    """
    entry = {
        "kind": "openrouter",
        "launch_command": [
            "/bin/openrouter",
            "-c",
            'model_reasoning_effort="high"',
            "-m",
            "stealth/ox-alpha",
            "/goal prompt",
        ],
        "observed_model": "stealth/ox-alpha",
    }
    command = tracker_sessions.build_restore_command(
        entry, runtime_session_id="or-runtime"
    )
    assert "-m" not in command
    assert "--model" not in command
    assert command == [
        "/bin/openrouter",
        "-c",
        'model_reasoning_effort="high"',
        "resume",
        "or-runtime",
    ]


def test_bare_codex_launch_does_not_corrupt_executable_position():
    """A bare ['/bin/codex'] launch must keep the executable first when a model
    is observed, and rebuild a valid resume argv."""
    assert tracker_sessions._prompt_index_in_launch_command(["/bin/codex"]) == -1
    with_model = tracker_sessions._command_with_model(
        "codex", ["/bin/codex"], "gpt-6-astra"
    )
    assert with_model == ["/bin/codex", "-m", "gpt-6-astra"]


def test_build_restore_command_repairs_misplaced_executable():
    """Registry rows corrupted by the old insert-before-argv0 bug still reopen."""
    entry = {
        "kind": "codex",
        "launch_command": ["-m", "gpt-6-astra", "/bin/codex"],
        "observed_model": "gpt-6-astra",
    }
    command = tracker_sessions.build_restore_command(
        entry, runtime_session_id="codex-runtime"
    )
    assert command[0] == "/bin/codex"
    assert command.count("-m") == 1
    assert command == ["/bin/codex", "-m", "gpt-6-astra", "resume", "codex-runtime"]


def test_update_runtime_session_id_persists_to_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Task",
        tmux_name="acc-codex-abc",
        session_id="abc",
        launch_command=["codex", "fix"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.update_runtime_session_id("abc", "runtime-99", root=tmp_path)
    assert updated is not None
    stored = tracker_sessions.get_session("abc", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "runtime-99"


def test_restore_session_recreates_missing_tmux(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        summary="Restore me",
        tmux_name="acc-grok-restore01",
        session_id="restore01",
        launch_env={},
        launch_command=[
            "/bin/grok",
            "--permission-mode",
            "bypassPermissions",
            "/goal Fix the original bug now",
        ],
        runtime_session_id="019f43ba-b518-76e1-8e18-42818648729e",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    calls: list[list[str]] = []

    def fake_create(tmux_name, project_path, inner_argv):
        calls.append([tmux_name, project_path, inner_argv])
        return 0

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", fake_create)

    assert tracker_sessions.restore_session("restore01", root=tmp_path) is True
    assert calls[0][0] == "acc-grok-restore01"
    assert calls[0][2][0] == "/bin/agent-command-center"
    inner = calls[0][2]
    assert "--resume" in inner
    assert "019f43ba-b518-76e1-8e18-42818648729e" in inner
    assert "Fix the original bug now" not in inner
    assert "/goal" not in inner


def test_prune_sessions_aborts_when_no_keep_target(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/only",
        project_name="only",
        summary="Only session",
        tmux_name="acc-grok-only0001",
        session_id="only0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "")
    with pytest.raises(tracker_sessions.PruneNoCurrentSession):
        tracker_sessions.prune_sessions(root=tmp_path)
    assert len(tracker_sessions.list_sessions(root=tmp_path)) == 1


def test_prune_sessions_keeps_current_tmux_session(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/keep",
        project_name="keep",
        summary="Keep me",
        tmux_name="acc-grok-keep0001",
        session_id="keep0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="grok",
        project_path="/drop",
        project_name="drop",
        summary="Drop me",
        tmux_name="acc-grok-drop0001",
        session_id="drop0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    killed: list[str] = []
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "acc-grok-keep0001")
    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", lambda name: killed.append(name))

    pruned = tracker_sessions.prune_sessions(root=tmp_path)
    assert pruned == ["drop0001"]
    assert killed == ["acc-grok-drop0001"]
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["id"] == "keep0001"
    assert rows[0]["tmux_name"] == "acc-grok-keep0001"


def test_attach_restores_gone_session_before_tmux_attach(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Gone session",
        tmux_name="acc-codex-gone01",
        session_id="gone01",
        launch_env={},
        launch_command=["codex", "hi"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "restore_session", lambda session_id, root=None, **kwargs: True)
    monkeypatch.setattr(
        tracker_sessions,
        "get_session",
        lambda session_id, root=None: {
            "id": session_id,
            "tmux_name": "acc-codex-gone01",
            "launch_command": ["codex", "hi"],
        },
    )
    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", lambda _name, window_title="": 0)

    assert tracker_sessions.attach_session("gone01", root=tmp_path) == 0


def test_attach_tmux_session_updates_outer_terminal_title(monkeypatch):
    """The direct attach path forwards the restored title to Kitty."""
    titles: list[str] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: "/usr/bin/tmux" if name == "tmux" else None,
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "set_tmux_window_title", lambda *_args: None)
    monkeypatch.setattr(tracker_sessions.os, "execvp", lambda *_args: None)

    assert (
        tracker_sessions.attach_tmux_session(
            "acc-codex-title01",
            window_title="Fix login · Agent command center · fix/restore-title",
            terminal_title_setter=titles.append,
        )
        == 127
    )
    assert titles == ["Fix login · Agent command center · fix/restore-title"]


def test_restore_all_sessions_only_restores_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/a",
        project_name="a",
        summary="live",
        tmux_name="acc-codex-live01",
        session_id="live01",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/b",
        project_name="b",
        summary="missing",
        tmux_name="acc-codex-miss01",
        session_id="miss01",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    def fake_status(entry):
        return "live" if entry["id"] == "live01" else "reopen"

    restored: list[str] = []
    monkeypatch.setattr(tracker_sessions, "session_status", fake_status)
    monkeypatch.setattr(
        tracker_sessions,
        "restore_session",
        lambda session_id, root=None, **kwargs: restored.append(session_id) or True,
    )

    assert tracker_sessions.restore_all_sessions(root=tmp_path) == 1
    assert restored == ["miss01"]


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


def test_spawn_terminal_uses_provider_class_for_kitty(monkeypatch):
    """A new Kitty process must receive the class backing its provider icon."""
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "ensure_provider_window_icon",
        lambda kind: f"kitty-acc-agent-{kind}",
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-qwen-test",
        title="Qwen task",
        kind="qwen",
    ) == 0
    assert launched
    assert launched[0][:3] == ["kitty", "--class", "kitty-acc-agent-qwen"]
    assert "--title" not in launched[0]
    assert "Qwen task" in launched[0][-1]


def test_antigravity_launch_spawns_branded_kitty_like_codex(monkeypatch, tmp_path):
    """Antigravity CLI launches must open a provider-classed Kitty window like Codex.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated XDG data home.
    Returns: None after asserting both antigravity and codex pass --class kitty-acc-agent-<kind>.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    for kind in ("codex", "antigravity"):
        assert tracker_sessions.should_attach_in_new_terminal(
            launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
            kind=kind,
            window_class="kitty",
            root=tmp_path,
        ) is True
        assert tracker_sessions.spawn_terminal_with_command(
            f"exec tmux attach -t acc-{kind}-test",
            title=f"{kind} task",
            kind=kind,
        ) == 0

    assert launched[0][:3] == ["kitty", "--class", "kitty-acc-agent-codex"]
    assert launched[1][:3] == ["kitty", "--class", "kitty-acc-agent-antigravity"]
    print(None)


def test_spawn_terminal_can_close_kitty_when_command_finishes(monkeypatch):
    """Temporary picker windows opt into Kitty's child-exit close behavior."""
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "ensure_provider_window_icon",
        lambda _kind: "kitty-acc-agent-codex",
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "agent-command-center transfer-menu --source-session source-id",
        title="Transfer task",
        kind="codex",
        close_on_child_exit=True,
    ) == 0
    assert launched[0][:5] == [
        "kitty",
        "--class",
        "kitty-acc-agent-codex",
        "--override",
        "close_on_child_death=yes",
    ]
    assert "--title" not in launched[0]
    assert "Transfer task" in launched[0][-1]


def _stub_spawn_placement(monkeypatch, placement, desktop="1"):
    """Route ``spawn_terminal_with_command`` placement calls into a capture list.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators;
        placement - placement returned for the ``/repo`` project path;
        desktop - mocked active X11 desktop output.

    Returns: the list collecting ``(pid, workspace, monitor, tile)`` requests.
    """
    print(f"monkeypatch={monkeypatch} placement={placement} desktop={desktop}")
    placed: list[tuple[int, int | None, int | None, str | None]] = []

    class Process:
        pid = 731

    monkeypatch.setattr(
        tracker_sessions.subprocess, "run",
        lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 0, desktop, ""),
    )
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "")
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"kitty", "xdotool"} else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "resolve_project_placement",
        lambda project_path, **_kwargs: (
            placement if project_path == "/repo" else ProjectPlacement()
        ),
    )
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_terminal_placement",
        lambda pid, workspace=None, monitor=None, tile=None: placed.append(
            (pid, workspace, monitor, tile)
        ),
    )
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", lambda *_a, **_k: Process())
    print(placed)
    return placed


def test_spawn_terminal_routes_project_monitor_after_kitty_maps(monkeypatch):
    """Route a new terminal to its project regardless of the issuing desktop.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(
        monkeypatch, ProjectPlacement(workspace=2, monitor=4, tile="right")
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/notes.json"},
    ) == 0
    assert placed == [(731, 2, 4, "right")]
    print(None)


def test_spawn_terminal_routes_workspace_without_a_monitor_row(monkeypatch):
    """A workspace-only project routes new windows from WS2 to its WS5.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement(workspace=5))

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
    ) == 0
    assert placed == [(731, 5, None, None)]
    print(None)


def test_spawn_terminal_keeps_project_workspace_when_the_view_is_unknown(monkeypatch):
    """Use the project workspace when the viewed desktop cannot be read.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement(workspace=5), desktop="")

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
    ) == 0
    assert placed == [(731, 5, None, None)]
    print(None)


def test_spawn_terminal_skips_placement_for_untagged_project(monkeypatch):
    """An untagged project retains location but still grids the new window."""
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement())

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/other",
    ) == 0
    assert placed == [(731, None, None, None)]


def test_transfer_source_workspace_reads_attached_x11_window(monkeypatch):
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/xdotool")
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _name: [(42, "/dev/pts/1")])
    monkeypatch.setattr(tracker_sessions, "_environ_from_pid", lambda _pid: {"WINDOWID": "12345"})
    commands = []
    monkeypatch.setattr(tracker_sessions.subprocess, "run", lambda argv, **_kw: (
        commands.append(argv) or subprocess.CompletedProcess(argv, 0, "3\n", "")
    ))
    assert tracker_sessions._transfer_source_workspace({"ACC_TRANSFER_SOURCE_TMUX": "acc-codex-old"}) == 4
    assert commands == [["/usr/bin/xdotool", "get_desktop_for_window", "12345"]]


def test_transfer_terminal_uses_source_workspace_when_project_is_untagged(monkeypatch):
    """An unassigned transfer retains its source workspace rather than the view.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement())
    monkeypatch.setattr(tracker_sessions, "_transfer_source_workspace", lambda _env: 4)
    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-new",
        project_path="/other",
        launch_env={"ACC_TRANSFER_SOURCE_TMUX": "acc-codex-old"},
    ) == 0
    assert placed == [(731, 4, None, None)]
    print(None)


def test_close_launching_kitty_window_targets_only_source_pane(monkeypatch):
    """CLI handoff should close its own Kitty id through its own listen socket."""
    launched: list[list[str]] = []
    monkeypatch.setenv("KITTY_WINDOW_ID", "73")
    monkeypatch.setenv("KITTY_LISTEN_ON", "unix:@source-kitty")
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: "/usr/bin/kitty" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.close_launching_kitty_window() is True
    assert launched == [
        [
            "/usr/bin/kitty",
            "@",
            "--to",
            "unix:@source-kitty",
            "close-window",
            "--match",
            "id:73",
        ]
    ]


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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state))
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    attached: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)

    def fake_attach(name, window_title=""):
        attached.append(name)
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
        env={"PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json"},
        command=["codex", "new task"],
        summary="New task",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(attached) == 1
    assert "new terminal" not in capsys.readouterr().err


def test_prune_greeting_harness_sessions_removes_matching_rows(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    attached: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)

    def fake_attach(name, window_title=""):
        attached.append(name)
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
        env={"PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-1"},
        command=["codex", "solo"],
        summary="Solo",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(attached) == 1
    assert "new terminal" not in capsys.readouterr().err


def test_notes_linked_plain_kitty_wrap_uses_branded_new_terminal(monkeypatch, tmp_path):
    """Command-line ga in a notes project must not keep a generic Kitty icon."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
            "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-cli",
        },
        command=["grok", "fix", "icons"],
        summary="Fix icons",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(routed) == 1
    assert closed == [True]


def test_restore_session_rejects_resolver_pre_launch_runtime_id(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Resolver stale",
        tmux_name="acc-codex-resstale1",
        session_id="resstale1",
        launch_command=["/bin/codex", "--yolo", "/goal original prompt"],
        runtime_session_id="old-runtime-id",
        pre_launch_runtime_session_id="old-runtime-id",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    calls: list[list[str]] = []

    def fake_create(tmux_name, project_path, inner_argv):
        calls.append(inner_argv)
        return 0

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", fake_create)

    assert tracker_sessions.restore_session(
        "resstale1",
        root=tmp_path,
        runtime_id_resolver=lambda _entry: "old-runtime-id",
        runtime_id_validator=lambda _entry, runtime_id: False,
    ) is True
    inner = calls[0]
    assert inner[-1] == "resume"
    assert "old-runtime-id" not in inner
    stored = tracker_sessions.get_session("resstale1", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "old-runtime-id"


def test_restore_session_rejects_stale_runtime_id_and_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Stale id restore",
        tmux_name="acc-codex-stale01",
        session_id="stale01",
        launch_command=["/bin/codex", "--yolo", "/goal original prompt"],
        runtime_session_id="old-runtime-id",
        pre_launch_runtime_session_id="old-runtime-id",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    calls: list[list[str]] = []

    def fake_create(tmux_name, project_path, inner_argv):
        calls.append(inner_argv)
        return 0

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", fake_create)

    assert tracker_sessions.restore_session(
        "stale01",
        root=tmp_path,
        runtime_id_resolver=lambda _entry: "fresh-runtime-id",
        runtime_id_validator=lambda _entry, runtime_id: runtime_id == "fresh-runtime-id",
    ) is True
    inner = calls[0]
    assert "fresh-runtime-id" in inner
    assert "old-runtime-id" not in inner
    assert "original prompt" not in inner
    stored = tracker_sessions.get_session("stale01", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "fresh-runtime-id"


def test_codex_wrapper_start_does_not_persist_pre_launch_runtime_id(monkeypatch, tmp_path):
    """Codex ``tracker start`` must not write the pre-launch latest session id."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
    monkeypatch.setenv("TMUX", "/tmp/tmux-0/default,123,0")
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Codex wrap",
        tmux_name="acc-codex-wrap001",
        session_id="wrap001",
        launch_command=["/bin/codex", "--yolo", "/goal build feature"],
        pre_launch_runtime_session_id="old-runtime-id",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker, "current_tmux_session_name", lambda: "acc-codex-wrap001")
    monkeypatch.setattr(tracker, "lookup_runtime_session_id", lambda *_args, **_kwargs: "old-runtime-id")
    monkeypatch.setattr(
        tracker,
        "runtime_session_id_exists",
        lambda _entry, runtime_id: runtime_id == "new-runtime-id",
    )

    start_args = tracker.parse_args(
        [
            "start",
            "--quiet",
            "--token",
            "codex-1",
            "--label",
            "Codex Agent",
            "--kind",
            "codex",
            "--pid",
            "999",
            "--cwd",
            "/repo",
            "--command",
            "codex build feature",
            "--voice",
            "af_bella",
            "--codex-home",
            "/home/user/.codex",
            "--project-path",
            "/repo",
            "--project-name",
            "repo",
        ]
    )
    assert tracker.cmd_start(start_args) == 0
    stored = tracker_sessions.get_session("wrap001", root=tmp_path)
    assert stored is not None
    assert stored.get("runtime_session_id", "") == ""

    monkeypatch.setattr(tracker, "lookup_runtime_session_id", lambda *_args, **_kwargs: "new-runtime-id")
    tracker.maybe_capture_wrapped_runtime_session_id("codex", "/repo", {"CODEX_HOME": "/home/user/.codex"})
    stored = tracker_sessions.get_session("wrap001", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "new-runtime-id"


def test_wrap_launch_spawns_detached_runtime_session_capture(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    spawned: list[dict[str, str]] = []
    live_sessions: set[str] = set()

    def fake_run(argv, check=False, **_kwargs):
        if argv[0] == "tmux" and "new-session" in argv:
            live_sessions.add(argv[argv.index("-s") + 1])
        class Result:
            returncode = 0
            stdout = ""

        return Result()

    def fake_spawn(**kwargs):
        spawned.append(kwargs)

    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live_sessions)
    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_runtime_session_id_capture", fake_spawn)

    assert tracker_sessions.wrap_launch_in_tmux(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        env={},
        command=["codex", "work"],
        summary="Detached capture",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    ) == 0
    assert len(spawned) == 1
    assert spawned[0]["tracker_executable"] == "/bin/agent-command-center"
    assert spawned[0]["kind"] == "codex"
    assert spawned[0]["project_path"] == "/repo"
    assert spawned[0]["tmux_name"].startswith("acc-codex-")


def test_cmd_capture_runtime_session_id_persists_new_upstream_id(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Capture me",
        tmux_name="acc-codex-cap0001",
        session_id="cap0001",
        launch_command=["/bin/codex", "--yolo", "/goal build"],
        pre_launch_runtime_session_id="old-runtime-id",
        tracker_executable=sys.executable,
        root=tmp_path,
    )
    lookups = iter(["old-runtime-id", "new-runtime-id"])

    monkeypatch.setattr(tracker, "lookup_runtime_session_id", lambda *_args, **_kwargs: next(lookups))
    monkeypatch.setattr(
        tracker,
        "runtime_session_id_exists",
        lambda _entry, runtime_id: runtime_id == "new-runtime-id",
    )
    monkeypatch.setattr(tracker.time, "sleep", lambda _seconds: None)

    args = tracker.parse_args(
        [
            "capture-runtime-session-id",
            "--kind",
            "codex",
            "--project",
            "/repo",
            "--tmux-name",
            "acc-codex-cap0001",
            "--attempts",
            "2",
            "--interval",
            "0.1",
        ]
    )
    assert tracker.cmd_capture_runtime_session_id(args) == 0
    stored = tracker_sessions.get_session("cap0001", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "new-runtime-id"


def test_codex_runtime_validation_rejects_other_parallel_launch(tmp_path):
    """A same-project rollout must belong to the ACC launch that claims it."""
    tracker = load_tracker_module()
    home = tmp_path / "codex-home"
    session_dir = home / "sessions" / "2026" / "09" / "23"
    session_dir.mkdir(parents=True)
    prompts = {"seagate": "/goal Mount Seagate disks", "backlog": "/goal Review backlog"}
    entries = {}
    for name, prompt in prompts.items():
        (session_dir / f"rollout-{name}.jsonl").write_text(
            "\n".join(json.dumps(item) for item in (
                {"type": "session_meta", "payload": {"id": name, "cwd": "/repo"}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "# AGENTS.md instructions"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": prompt}]}},
            )) + "\n"
        )
        entries[name] = tracker_sessions.record_session(
            kind="codex", project_path="/repo", project_name="repo",
            summary=name, tmux_name=f"acc-codex-{name}", session_id=name,
            launch_env={"CODEX_HOME": str(home)}, launch_command=["codex", prompt],
            copy_prompt=prompt, root=tmp_path,
        )

    assert tracker.runtime_session_id_exists(entries["seagate"], "seagate")
    assert tracker.runtime_session_id_exists(entries["backlog"], "backlog")
    assert not tracker.runtime_session_id_exists(entries["seagate"], "backlog")
    assert not tracker.runtime_session_id_exists(entries["backlog"], "seagate")


def test_codex_runtime_validation_accepts_matching_image_launch(tmp_path):
    """Codex image messages may replace the textual prompt with image content."""
    tracker = load_tracker_module()
    home = tmp_path / "codex-home"
    session_dir = home / "sessions" / "2026" / "09" / "23"
    session_dir.mkdir(parents=True)
    image_path = str(tmp_path / "clipboard.png")
    prompt = "/goal read this image\n\nBefore starting work"
    (session_dir / "rollout-image.jsonl").write_text("\n".join(json.dumps(item) for item in (
        {"type": "session_meta", "payload": {"id": "image", "cwd": "/repo"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user",
            "content": [
                {"type": "input_text", "text": f'<image path="{image_path}">'},
                {"type": "input_image", "image_url": "data:image/png;base64,AAAA"},
                {"type": "input_text", "text": "Codex could not read the textual prompt"},
            ]}},
    )) + "\n")
    entry = tracker_sessions.record_session(
        kind="codex", project_path="/repo", project_name="repo", summary="Image read",
        tmux_name="acc-codex-image", session_id="image", launch_env={"CODEX_HOME": str(home)},
        launch_command=["codex", "--image", image_path, prompt],
        copy_prompt="/goal read this image", root=tmp_path,
    )
    assert tracker.runtime_session_id_exists(entry, "image")
    entry["launch_command"][2] = str(tmp_path / "other.png")
    assert not tracker.runtime_session_id_exists(entry, "image")


def test_codex_runtime_lookup_matches_parallel_launch_prompts(tmp_path, monkeypatch):
    """Two near-simultaneous launches select their own opening transcripts."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "claimed_runtime_session_ids", lambda *_args, **_kwargs: set())
    home = tmp_path / "codex-home"
    session_dir = home / "sessions" / "2026" / "09" / "23"
    session_dir.mkdir(parents=True)
    entries = {}
    for name, prompt, started in (
        ("seagate", "/goal Mount Seagate disks", "2026-09-23T10:00:01Z"),
        ("backlog", "/goal Review backlog", "2026-09-23T10:00:06Z"),
    ):
        path = session_dir / f"rollout-{name}.jsonl"
        path.write_text("\n".join(json.dumps(item) for item in (
            {"type": "session_meta", "payload": {
                "id": name, "cwd": "/repo", "timestamp": started,
            }},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": prompt}]}},
        )) + "\n")
        entries[name] = {
            "id": name, "kind": "codex", "project_path": "/repo",
            "created_at": "2026-09-23T10:00:00Z", "copy_prompt": prompt,
            "launch_command": ["codex", prompt], "launch_env": {"CODEX_HOME": str(home)},
        }

    for name, entry in entries.items():
        assert tracker.lookup_runtime_session_id(
            "codex", "/repo", entry["launch_env"], entry=entry
        ) == name

    # Identical opening prompts cannot be assigned safely by recency alone.
    backlog_path = session_dir / "rollout-backlog.jsonl"
    backlog_items = [json.loads(line) for line in backlog_path.read_text().splitlines()]
    backlog_items[1]["payload"]["content"][0]["text"] = entries["seagate"]["copy_prompt"]
    backlog_path.write_text("\n".join(json.dumps(item) for item in backlog_items) + "\n")
    assert tracker.lookup_runtime_session_id(
        "codex", "/repo", entries["seagate"]["launch_env"], entry=entries["seagate"]
    ) == ""


def test_cmd_sessions_prune_fails_when_no_current_session(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/only",
        project_name="only",
        summary="Only session",
        tmux_name="acc-grok-only0001",
        session_id="only0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "")
    result = tracker.cmd_sessions_prune(tracker.parse_args(["sessions", "prune"]))
    assert result == 1
    assert len(tracker_sessions.list_sessions(root=tmp_path)) == 1


def test_close_transfer_source_kills_only_authorized_source(monkeypatch, tmp_path):
    """Receiver metadata authorizes one old tmux session, never the caller."""
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Source",
        tmux_name="acc-claude-source",
        session_id="source",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-claude-source"
        },
        root=tmp_path,
    )
    live = {"acc-claude-source", "acc-codex-receiver"}
    events: list[str] = []
    monkeypatch.setattr(
        tracker_sessions, "current_tmux_session_name", lambda: "acc-codex-receiver"
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", live.__contains__)

    def kill(name):
        events.append(f"kill:{name}")
        if events.count(f"kill:{name}") > 1:
            live.discard(name)

    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", kill)

    def before_close(source, closing):
        events.append(f"suppress:{source['id']}:{closing}")
        return True

    assert tracker_sessions.close_transfer_source(root=tmp_path, before_close=before_close) == (
        False, "source_session_close_failed"
    )
    assert tracker_sessions.get_session("source", root=tmp_path) is not None
    closed, reason = tracker_sessions.close_transfer_source(root=tmp_path, before_close=before_close)

    assert (closed, reason) == (True, "closed")
    assert events == [
        "suppress:source:True", "kill:acc-claude-source", "suppress:source:False",
        "suppress:source:True", "kill:acc-claude-source",
    ]
    assert tracker_sessions.get_session("source", root=tmp_path) is None
    assert tracker_sessions.get_session("receiver", root=tmp_path) is not None


def test_close_transfer_source_refuses_unmarked_or_self_source(monkeypatch, tmp_path):
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        root=tmp_path,
    )
    monkeypatch.setattr(
        tracker_sessions, "current_tmux_session_name", lambda: "acc-codex-receiver"
    )
    assert tracker_sessions.close_transfer_source(root=tmp_path) == (
        False,
        "not_a_transfer_receiver",
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Receiver",
        tmux_name="acc-codex-receiver",
        session_id="receiver",
        launch_env={
            tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-codex-receiver"
        },
        root=tmp_path,
    )
    assert tracker_sessions.close_transfer_source(root=tmp_path) == (
        False,
        "refusing_to_close_current_session",
    )


def test_close_transfer_source_cli_reports_success(monkeypatch, tmp_path, capsys):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "close_transfer_source", lambda **_kwargs: (True, "closed"))
    args = tracker.parse_args(["sessions", "close-transfer-source"])
    assert tracker.run_cli(args) == 0
    assert "Closed transferred source session" in capsys.readouterr().out


def test_transfer_source_close_does_not_announce_old_agent_finish(monkeypatch):
    """A receiver takeover closes the old pane without speaking its old task."""
    tracker = load_tracker_module()
    state = {
        "agents": {"old-token": {
            "token": "old-token", "kind": "codex", "label": "Old wall tracking",
            "feature_key": "launch-old-wall", "voice": "af_test",
            "agent_display": "Codex Agent", "project_name": "webar-demo",
        }},
        "qwen_queue": [],
    }
    source = {"id": "old-source", "launch_env": {"CODEX_AGENT_FEATURE_KEY": "launch-old-wall"}}
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext(state))
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda _state: [])
    monkeypatch.setattr(tracker, "maybe_capture_wrapped_runtime_session_id", lambda *_args: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda _state: None)
    announcements = []
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *_args: announcements.append(True))

    def close(*, before_close):
        assert before_close(source, True)
        return True, "closed"

    monkeypatch.setattr(tracker, "close_transfer_source", close)
    assert tracker.cmd_sessions_close_transfer_source(None) == 0
    assert tracker.cmd_finish(type("Args", (), {"token": "old-token", "status": 0})()) == 0
    assert announcements == []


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


def test_cmd_sessions_restore_noop_when_boot_restore_disabled(monkeypatch, tmp_path, capsys):
    """Check that disabled login recovery leaves a saved session alone.

    Parameters: monkeypatch - isolated boot preference; tmp_path - registry root; capsys - command output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "0")
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Inactive",
        tmux_name="acc-codex-inactive1",
        session_id="inactive1",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    restored: list[int] = []
    monkeypatch.setattr(tracker, "restore_all_sessions", lambda **_kwargs: restored.append(1) or 1)
    assert tracker.cmd_sessions_restore(tracker.parse_args(["sessions", "restore"])) == 0
    assert restored == []
    assert "disabled" in capsys.readouterr().out
    print(None)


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


def _stub_inplace_placement(monkeypatch, placement, desktop="1"):
    """Route in-place window placement calls into a capture list.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators;
        placement - placement returned for the ``/repo`` project path;
        desktop - mocked active X11 desktop output.

    Returns: the list collecting ``(window_id, workspace, monitor, tile)`` requests.
    """
    print(f"monkeypatch={monkeypatch} placement={placement} desktop={desktop}")
    placed: list[tuple[str, int | None, int | None, str | None]] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        tracker_sessions.subprocess, "run",
        lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 0, desktop, ""),
    )

    monkeypatch.setattr(
        tracker_sessions,
        "resolve_project_placement",
        lambda project_path, **_kwargs: (
            placement if project_path == "/repo" else ProjectPlacement()
        ),
    )
    monkeypatch.setattr(tracker_sessions, "current_window_id", lambda: "0x4000012")
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_window_placement",
        lambda window_id, workspace=None, monitor=None, tile=None: placed.append(
            (window_id, workspace, monitor, tile)
        ),
    )
    print(placed)
    return placed


def test_inplace_attach_moves_the_launching_window_to_the_project(monkeypatch):
    """Route an in-place launch to its project workspace and monitor tile.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(
        monkeypatch, ProjectPlacement(workspace=4, monitor=2, tile="left")
    )

    tracker_sessions.place_current_window_for_project(
        "/repo", launch_env={"PHRASE_AUTOMATION_NOTES_FILE": "/notes.json"}
    )

    assert placed == [("0x4000012", 4, 2, "left")]
    print(None)


def test_inplace_attach_places_a_workspace_only_project(monkeypatch):
    """Route an in-place launch to its workspace-only project assignment.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4))

    tracker_sessions.place_current_window_for_project("/repo")

    assert placed == [("0x4000012", 4, None, None)]
    print(None)


def test_inplace_attach_keeps_project_workspace_when_the_view_is_unknown(monkeypatch):
    """Use the project workspace when an in-place launch cannot read the view.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4), desktop="")

    tracker_sessions.place_current_window_for_project("/repo")

    assert placed == [("0x4000012", 4, None, None)]
    print(None)


def test_inplace_attach_leaves_an_untagged_project_alone(monkeypatch):
    """An untagged project must not move the user's terminal anywhere."""
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement())

    tracker_sessions.place_current_window_for_project("/other")

    assert placed == []


def test_inplace_attach_without_a_project_path_places_nothing(monkeypatch):
    """A launch with no project path never touches the current window."""
    placed = _stub_inplace_placement(monkeypatch, ProjectPlacement(workspace=4))

    tracker_sessions.place_current_window_for_project("")

    assert placed == []


def test_inplace_attach_survives_a_placement_lookup_failure(monkeypatch):
    """Placement problems must never block the agent from attaching."""

    def boom(*_args, **_kwargs):
        raise OSError("no display")

    monkeypatch.setattr(tracker_sessions, "resolve_project_placement", boom)
    # Must not raise; the attach continues without placement.
    tracker_sessions.place_current_window_for_project("/repo")


@pytest.mark.parametrize(
    "assigned,window_id,expected",
    [(False, "41943051", 1), (True, "41943051", 0), (False, "", 0)],
)
def test_rescan_places_newly_discovered_project(monkeypatch, assigned, window_id, expected):
    """A home launch gains placement once; later title changes preserve manual moves."""
    entry = {"id": "discovered", "tmux_name": "acc-test", "project_path": "/home/example"}
    worktree = "/projects/.worktrees/phrase_automation/task"
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: worktree)
    def placement_for(path, **kwargs):
        return ProjectPlacement(workspace=4) if path == worktree or assigned else ProjectPlacement()

    monkeypatch.setattr(tracker_sessions, "resolve_project_placement", placement_for)
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda name: [(123, "/dev/pts/test")])
    monkeypatch.setattr(tracker_sessions, "_environ_from_pid", lambda pid: {"WINDOWID": window_id})
    placements = []
    monkeypatch.setattr(tracker_sessions, "schedule_window_placement", lambda wid, **kw: placements.append((wid, kw)))
    current = {"title": "Environment variable shorthand - no worktree"}
    for desired in ("Environment variable shorthand - task", "Environment variable shorthand - task [1 merge]"):
        tracker_sessions.rescan_live_session_titles(
            list_entries=lambda: [entry], is_live=lambda name: True,
            read_title=lambda name: current["title"],
            write_title=lambda name, title: current.update(title=title),
            compose_title=lambda entry: desired,
        )
    assert len(placements) == expected
    if expected:
        assert placements == [(window_id, {"workspace": 4, "monitor": None, "tile": None})]


def test_new_tmux_pane_has_maximum_history_before_output(monkeypatch, tmp_path):
    """A fresh server and later sessions retain output beyond tmux's default cap."""
    import shutil
    import time

    if not shutil.which("tmux"):
        pytest.skip("tmux is unavailable")
    real_run = subprocess.run
    socket = str(tmp_path / "tmux.sock")
    config = tmp_path / "tmux.conf"
    config.write_text("set -g history-limit 20\n", encoding="utf-8")

    def isolated_run(argv, **kwargs):
        assert argv[0] == "tmux"
        return real_run(["tmux", "-S", socket, "-f", str(config), *argv[1:]], **kwargs)

    monkeypatch.setattr(tracker_sessions.subprocess, "run", isolated_run)
    try:
        for name in ("first", "second"):
            assert tracker_sessions.create_tmux_agent_session(
                name, str(tmp_path),
                ["bash", "--noprofile", "--norc", "-c",
                 "printf 'BEGIN-HISTORY\\n'; seq 1 3000; printf 'END-HISTORY\\n'; sleep 30"],
            ) == 0
            deadline = time.monotonic() + 5
            while True:
                captured = isolated_run(
                    ["tmux", "capture-pane", "-p", "-S", "-", "-t", name],
                    capture_output=True, text=True, check=True,
                ).stdout
                if "END-HISTORY" in captured or time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            assert "END-HISTORY" in captured
            assert "BEGIN-HISTORY" in captured
            limit = isolated_run(
                ["tmux", "display-message", "-p", "-t", name, "#{history_limit}"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            assert limit == "2147483647"
    finally:
        real_run(["tmux", "-S", socket, "kill-server"], capture_output=True, check=False)


@pytest.mark.parametrize("kind", ["qwen", "api", "openrouter", "nvidia", "grok", "claude", "cline", "opencode"])
def test_native_launch_applies_history_defaults_without_changing_prompt(monkeypatch, tmp_path, kind):
    """The final execution boundary covers fresh, raw, and restored harnesses."""
    tracker = load_tracker_module()
    captured = {}
    monkeypatch.setattr(tracker, "require_git_project_root", lambda *_: None)
    monkeypatch.setattr(tracker.os, "chdir", lambda *_: None)
    monkeypatch.setattr(tracker, "load_claude_oauth_token", lambda env: env)
    monkeypatch.setattr(tracker, "cmd_start", lambda *_: None)
    monkeypatch.setattr(tracker, "cmd_finish", lambda *_: None)
    monkeypatch.setattr(tracker, "append_log", lambda *_: None)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    for key in ("CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN", "CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL"):
        monkeypatch.delenv(key, raising=False)

    def fake_run(command, env, **kwargs):
        captured.update(command=command, env=env)
        return subprocess.CompletedProcess(command, 0)

    def fake_exec(_file, command, env):
        fake_run(command, env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker.os, "execvpe", fake_exec)
    prompt = "explain --help and $literal words"
    command = [kind, "--model", "chosen-model", prompt]
    with pytest.raises(SystemExit) as result:
        tracker.cmd_session_exec(argparse.Namespace(
            kind=kind, project=str(tmp_path), env_json='{}', command=command,
        ))
    assert result.value.code == 0
    actual = captured["command"]
    assert actual[-3:] == command[-3:]
    if kind in {"qwen", "api", "openrouter", "nvidia"}:
        assert actual[1:3] == ["-c", "tui.terminal_resize_reflow_max_rows=2147483647"]
    elif kind == "grok":
        assert actual[1:3] == ["--minimal", "--no-alt-screen"]
    elif kind == "opencode":
        assert actual == command
        assert "--replay-limit" not in actual
    elif kind == "claude":
        assert captured["env"]["CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN"] == "1"
        assert captured["env"]["CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL"] == "1"
    else:
        assert actual == command  # Cline already defaults to native terminal output.


@pytest.mark.parametrize("kind", ["codex", "qwen", "api", "openrouter", "nvidia", "grok", "claude", "cline", "opencode"])
def test_history_defaults_leave_information_probes_untouched(kind):
    tracker = load_tracker_module()
    env = {}
    for flag in ("--help", "--version", "-h", "-V"):
        argv = [kind, flag]
        assert tracker.terminal_history_command(kind, argv, env) == argv
        assert env == {}


def test_history_defaults_preserve_explicit_modes_and_headless_commands():
    """Keep explicit renderer flags and non-interactive subcommands unchanged.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    for argv in (
        ["grok", "--minimal", "--no-alt-screen", "two words"],
        ["grok", "--print", "two words"],
        ["opencode", "run", "two words"],
        ["opencode", "export", "session-id"],
        ["opencode", "mini", "--no-replay"],
        ["opencode", "--mini=false"],
        ["opencode", "mini", "--replay-limit", "500"],
    ):
        assert tracker.terminal_history_command(argv[0], argv, {}) == argv
    env = {"CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN": "0", "CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL": "0"}
    assert tracker.terminal_history_command("claude", ["claude", "--resume", "id"], env) == ["claude", "--resume", "id"]
    assert set(env.values()) == {"0"}
    for argv in (["qwen"], ["qwen", "resume", "id"], ["qwen", "-c", "tui.terminal_resize_reflow_max_rows=50", "two words"]):
        assert tracker.terminal_history_command("qwen", argv, {}) == [argv[0], "-c", "tui.terminal_resize_reflow_max_rows=2147483647", *argv[1:]]
    print(None)


def test_focused_title_lookup_reads_only_matching_summary_transcripts(monkeypatch):
    """A large bookmark registry must not delay a focused history request."""
    rows = [dict(id=str(i), summary=f"Unrelated task {i}") for i in range(1200)]
    chosen = dict(id="chosen", summary="Workspace highlight boundary")
    rows.append(chosen)
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: rows)
    seen = []

    def title(entry):
        seen.append(entry["id"])
        assert entry["id"] == "chosen", "unrelated transcript scanned"
        return "Workspace highlight boundary - acc_fix-boundary ·2"

    monkeypatch.setattr(tracker_sessions, "session_window_title", title)
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: "/worktree")
    resolved = tracker_sessions.resolve_transfer_session_by_window_title(
        "Workspace highlight boundary - acc_fix-boundary ·2")
    assert resolved["id"] == "chosen"
    assert seen == ["chosen"]
    seen.clear()
    assert tracker_sessions.resolve_transfer_session_by_window_title("Unregistered window") is None
    assert seen == []


def test_focused_title_lookup_accepts_changed_count_but_checks_worktree(monkeypatch):
    """The dynamic count badge is decoration; the worktree remains identity."""
    chosen = dict(id="chosen", summary="Task")
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: [chosen])
    monkeypatch.setattr(tracker_sessions, "session_window_title", lambda entry: "Task - wt ·3")
    monkeypatch.setattr(tracker_sessions, "_session_worktree_path", lambda entry: "/wt")
    assert tracker_sessions.resolve_transfer_session_by_window_title("Task - wt ·2")["id"] == "chosen"
    assert tracker_sessions.resolve_transfer_session_by_window_title("Task - other ·3") is None


class _TerminalProcess:
    """Stand in for a spawned terminal process.

    Parameters: none. The constructor records the process id, exit poll, and
        stderr bytes used by spawn tests.

    Returns: None.
    """

    def __init__(self, pid, exit_code, stderr=b""):
        """Store the fake process outcome.

        Parameters: self - the process stand-in; pid - reported process id;
            exit_code - poll result, or None while the process stays up;
            stderr - bytes the failed launcher would have written.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} pid={pid} exit_code={exit_code} stderr={stderr}")
        self.pid = pid
        self.exit_code = exit_code
        self.stderr = stderr if isinstance(stderr, bytes) else stderr
        print(None)

    def poll(self):
        """Return the stored exit code.

        Parameters: self - the process stand-in.

        Returns: the exit code, or None when the process is still running.
        """
        print(f"self={object.__repr__(self)}")
        print(self.exit_code)
        return self.exit_code

    def read(self):
        """Return the stored stderr bytes.

        Parameters: self - unused; this method is not used on the process.

        Returns: empty bytes.
        """
        print(f"self={object.__repr__(self)}")
        print(b"")
        return b""


class _Stderr:
    """Readable stderr stand-in for a failed terminal launch.

    Parameters: none.

    Returns: None.
    """

    def __init__(self, payload):
        """Store stderr bytes.

        Parameters: self - the stderr stand-in; payload - bytes to return.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} payload={payload}")
        self.payload = payload
        print(None)

    def read(self):
        """Return the stored stderr bytes.

        Parameters: self - the stderr stand-in.

        Returns: the stored payload.
        """
        print(f"self={object.__repr__(self)}")
        print(self.payload)
        return self.payload


def test_spawn_terminal_falls_back_when_kitty_exits(monkeypatch):
    """Open the next emulator when Kitty quits before its window exists.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    launched = []
    placed = []
    dead = _TerminalProcess(111, 1, b"")
    dead.stderr = _Stderr(b"Failed to create GLFW temp window\n")
    live = _TerminalProcess(222, None)

    def which(name):
        """Return a path for the two emulators under test.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake path for Kitty or GNOME Terminal, otherwise None.
        """
        print(f"name={name}")
        if name in {"kitty", "gnome-terminal"}:
            print(f"/usr/bin/{name}")
            return f"/usr/bin/{name}"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Record one launcher argv and return its scripted process.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: the dead Kitty process, then the live GNOME Terminal process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        launched.append(list(command))
        process = dead if command[0] == "kitty" else live
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_terminal_placement",
        lambda pid, workspace=None, monitor=None, tile=None: placed.append(pid),
    )
    result = tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        title="Prompt refinement",
        kind="codex",
    )
    assert result == 0
    assert [item[0] for item in launched] == ["kitty", "gnome-terminal"]
    assert placed == [222]
    print(None)


def test_spawn_terminal_keeps_live_kitty(monkeypatch):
    """Keep Kitty when its process is still running after startup.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    launched = []

    def which(name):
        """Return a path for Kitty and GNOME Terminal.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake path for those emulators, otherwise None.
        """
        print(f"name={name}")
        if name in {"kitty", "gnome-terminal"}:
            print(f"/usr/bin/{name}")
            return f"/usr/bin/{name}"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Record the launcher and return a Kitty process that stays up.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: a live Kitty process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        launched.append(list(command))
        process = _TerminalProcess(333, None)
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(tracker_sessions, "schedule_terminal_placement", lambda *_a, **_k: None)
    result = tracker_sessions.spawn_terminal_with_command("exec tmux attach -t acc-codex-test")
    assert result == 0
    assert [item[0] for item in launched] == ["kitty"]
    print(None)


def test_spawn_terminal_reports_failure_when_every_foreground_terminal_exits(monkeypatch):
    """Report failure when every foreground terminal dies immediately.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    messages = []

    def which(name):
        """Return a path for Kitty only.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake Kitty path, otherwise None.
        """
        print(f"name={name}")
        if name == "kitty":
            print("/usr/bin/kitty")
            return "/usr/bin/kitty"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Return a Kitty process that has already exited.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: an exited Kitty process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        process = _TerminalProcess(444, 1)
        process.stderr = _Stderr(b"GLX: Failed to create context\n")
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(tracker_sessions, "schedule_terminal_placement", lambda *_a, **_k: None)
    monkeypatch.setattr(tracker_sessions, "zenity_error", lambda message: messages.append(message))
    result = tracker_sessions.spawn_terminal_with_command("exec tmux attach -t acc-codex-test")
    assert result == 1
    assert messages
    print(None)


def test_native_goal_launch_capture_matches_goal_event(tmp_path, monkeypatch):
    """Bind a native goal launch to its own rollout, including image goals.

    Parameters: tmp_path - isolated registry and account; monkeypatch - lookup fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "claimed_runtime_session_ids", lambda *_args, **_kwargs: set())
    home = tmp_path / "account"
    folder = home / "sessions" / "2026" / "11" / "14"
    folder.mkdir(parents=True)
    prompt = "/goal investigate the image"
    entry = {"id": "session", "kind": "codex", "project_path": "/repo",
             "created_at": "2026-11-13T23:24:57Z", "copy_prompt": prompt,
             "launch_command": ["codex", "--image", "/tmp/image.png", "--", prompt],
             "launch_env": {"CODEX_HOME": str(home)}}
    path = folder / "rollout-thread.jsonl"
    records = [
        {"type": "session_meta", "payload": {"id": "thread", "cwd": "/repo", "timestamp": "2026-11-13T23:25:01Z"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<codex_internal_context source=\"user_goal\">"}]}},
        {"type": "event_msg", "payload": {"type": "thread_goal_updated", "goal": {"objective": "investigate the image\n\nReferenced image files:\n- [Image #1]: /home/user/.codex/attachments/image.png", "status": "active"}}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": []}},
    ]
    path.write_text("\n".join(map(json.dumps, records)) + "\n")
    assert tracker.lookup_runtime_session_id("codex", "/repo", entry["launch_env"], entry=entry) == "thread"
    assert tracker.runtime_session_id_exists(entry, "thread")
    records[2]["payload"]["goal"]["objective"] = "investigate the image elsewhere"
    path.write_text("\n".join(map(json.dumps, records)) + "\n")
    assert tracker.lookup_runtime_session_id("codex", "/repo", entry["launch_env"], entry=entry) == ""
    print(None)


@pytest.mark.parametrize("display,expected", [
    ("GPT-6.2-Sol", "gpt-6.2-sol"),
    ("GPT-6.2-Astra", "gpt-6.2-astra"),
    ("GPT-6.1-Sol", "gpt-6.1-sol"),
    ("GPT-6-Sol", "gpt-6.1-sol"),
])
def test_restore_codex_model_display_labels(display, expected):
    """Resume Codex sessions with canonical IDs for observed model labels.

    Parameters: display - model label observed in the pane; expected - API model ID.
    Returns: None.
    """
    print(f"display={display} expected={expected}")
    entry = {"kind": "codex", "launch_command": ["/bin/codex", "-m", display], "observed_model": display}
    result = tracker_sessions.build_restore_command(entry, runtime_session_id="runtime")
    assert result == ["/bin/codex", "-m", expected, "resume", "runtime"], display
    print(None)


@pytest.mark.parametrize("shared_conversation", [False, True])
def test_concurrent_startup_attaches_claim_inferred_conversations_once(
    monkeypatch, tmp_path, shared_conversation,
):
    """Run concurrent startup attaches with dummy panes and a real isolated registry.

    Parameters: monkeypatch - startup environment and dummy launch effects;
        tmp_path - isolated ACC state and project; shared_conversation - use the same inferred ID for both bookmarks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} shared_conversation={shared_conversation}")
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock

    monkeypatch.setenv("PHRASE_AUTOMATION_STARTUP_RESTORE", "1")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: False)
    monkeypatch.setattr(tracker_sessions, "_boot_continuation", lambda *args: ("", ""))
    create_pane = Mock(return_value=0)
    open_terminal = Mock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create_pane)
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", open_terminal)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_title_reassert", lambda session_id: None)

    candidate_ids = {"first": "native-first", "second": "native-second"}
    if shared_conversation:
        candidate_ids["second"] = "native-first"
    for session_id in candidate_ids:
        tracker_sessions.record_session(
            kind="qwen", project_path=str(tmp_path), project_name="dummy", summary=session_id,
            tmux_name=f"acc-qwen-{session_id}", session_id=session_id,
            launch_command=["qwen", f"Dummy task {session_id}"], copy_prompt=f"Dummy task {session_id}",
            root=tmp_path,
        )

    both_resolved = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attaches = [pool.submit(
            tracker_sessions.attach_session_in_new_terminal, session_id, root=tmp_path,
            runtime_id_resolver=lambda entry: candidate_ids[entry["id"]],
            runtime_id_validator=lambda entry, candidate: both_resolved.wait(timeout=5) in (0, 1),
        ) for session_id in candidate_ids]
        statuses = sorted(attach.result() for attach in attaches)

    saved = {
        row["id"]: row["runtime_session_id"] for row in tracker_sessions.list_sessions(root=tmp_path)
        if row.get("runtime_session_id")
    }
    assert len(saved) == (1 if shared_conversation else 2), saved
    assert all(candidate_ids[session_id] == runtime_id for session_id, runtime_id in saved.items())
    assert statuses == ([0, 1] if shared_conversation else [0, 0])
    assert create_pane.call_count == open_terminal.call_count == len(saved)
    for call in create_pane.call_args_list:
        pane_name, _, argv = call.args
        assert argv[-2:] == ["resume", saved[pane_name.removeprefix("acc-qwen-")]]
    print(None)


@pytest.mark.parametrize("selection, expected_restore", [
    ("bound", True),
    ("explicit", True),
    ("missing", False),
    ("malformed", False),
    ("claimed", False),
])
def test_cmd_sessions_restore_antigravity_exact_conversation(monkeypatch, tmp_path, capsys, selection, expected_restore):
    """Use the login entrypoint to open only an exact, existing Antigravity conversation.

    Parameters: monkeypatch - isolated provider and tmux environment; tmp_path - temporary registry and native home; capsys - command output capture; selection - saved registry variant; expected_restore - whether the selected pane may open.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys} selection={selection} expected_restore={expected_restore}")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "1")
    tracker = load_tracker_module()
    conversation = "12345678-1111-2222-3333-444444444444"
    directory = tmp_path / ".gemini/antigravity-cli/conversations"
    directory.mkdir(parents=True)
    (directory / f"{conversation}.db").touch()
    stored_id = {
        "explicit": "",
        "missing": "12345678-1111-2222-3333-555555555555",
        "malformed": "../other",
    }.get(selection, conversation)
    command = ["antigravity-acc", "--model", "gemini", "--effort=high"]
    command += ["--resume=" + conversation] if selection == "explicit" else ["-i", "original prompt"]
    tracker_sessions.record_session(
        kind="antigravity", project_path=str(tmp_path), project_name="repo", summary="Antigravity work",
        tmux_name="acc-antigravity-restore", session_id="restore", runtime_session_id=stored_id,
        launch_command=command, tracker_executable="agent-command-center", root=tmp_path,
    )
    if selection == "claimed":
        tracker_sessions.record_session(
            kind="antigravity", project_path=str(tmp_path), project_name="repo", summary="Existing session",
            tmux_name="acc-antigravity-live", session_id="live", runtime_session_id=conversation,
            launch_command=["antigravity-acc"], tracker_executable="agent-command-center", root=tmp_path,
        )
    calls = []
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name == "acc-antigravity-live")
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session",
                        lambda name, path, argv: calls.append((name, path, argv)) or 0)
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", lambda *_args: None)

    assert tracker.cmd_sessions_restore(tracker.parse_args(["sessions", "restore"])) == 0
    assert f"Restored {int(expected_restore)} agent session(s)." in capsys.readouterr().out
    if expected_restore:
        name, cwd, inner = calls[0]
        assert name == "acc-antigravity-restore" and cwd == str(tmp_path)
        env_index = inner.index("--env-json") + 1
        assert json.loads(inner[env_index])["ACC_ANTIGRAVITY_SESSION_ID"] == "restore"
        assert inner[env_index + 1:] == [
            "antigravity-acc", "--model", "gemini", "--effort=high", "--conversation", conversation,
        ]
        stored = tracker_sessions.get_session("restore", root=tmp_path)
        assert stored["runtime_session_id"] == conversation
    else:
        assert calls == []
        assert tracker_sessions.get_session("restore", root=tmp_path)["runtime_session_id"] == stored_id
    print(None)


def test_cmd_sessions_restore_selects_only_detached_panes(monkeypatch, tmp_path, capsys):
    """Apply one pane-only login policy to every registered harness.

    Parameters: monkeypatch - isolated settings and pane operations; tmp_path - registry root;
        capsys - command output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    from unittest.mock import Mock

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker = load_tracker_module()
    kinds = tracker_sessions.SESSION_KINDS
    for kind in kinds:
        tracker_sessions.record_session(
            kind=kind, project_path=str(tmp_path), project_name="repo", summary=kind,
            tmux_name=f"acc-{kind}-fixture", session_id=kind, root=tmp_path,
        )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    restore = Mock(return_value=True)
    spawn = Mock()
    monkeypatch.setattr(tracker_sessions, "restore_session", restore)
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", spawn)
    for setting, expected in (
        *((kind, {kind}) for kind in kinds),
        ("Antigravity, vibe", {"antigravity", "vibe"}),
        ("1", kinds),
        ("0", set()),
        ("", set()),
        ("antigravity,unknown", set()),
        ("vibe,codex:bad-id", set()),
    ):
        restore.reset_mock()
        monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", setting)
        args = tracker.parse_args(["sessions", "restore"])
        assert args.func(args) == 0, setting
        assert sorted(call.args[0] for call in restore.call_args_list) == sorted(expected), setting
        assert all(call.kwargs["boot_restore"] for call in restore.call_args_list), setting
        assert tracker_sessions.restore_on_boot_enabled() == bool(expected), setting
        output = capsys.readouterr().out
        assert (f"Restored {len(expected)} agent session(s)." in output if expected else "disabled" in output), setting
        spawn.assert_not_called()
    print(None)


@pytest.mark.parametrize("live", [False, True])
def test_cmd_sessions_restore_ignores_saved_window_pins(monkeypatch, tmp_path, live, capsys):
    """An old login pin must leave even a valid conversation and detached pane alone.

    Parameters: monkeypatch - isolated home and tmux operations; tmp_path - registry and native home;
        live - whether the selected pane already exists; capsys - command output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} live={live} capsys={capsys}")
    from unittest.mock import Mock

    root = tmp_path / "tracker"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(root))
    monkeypatch.delenv("PHRASE_AUTOMATION_STARTUP_RESTORE", raising=False)
    tracker = load_tracker_module()
    bookmark = "ab" * 16
    tmux_name = f"acc-antigravity-{bookmark[:12]}"
    native_id = "12345678-1111-2222-3333-444444444444"
    history = tmp_path / ".gemini/antigravity-cli/conversations"
    history.mkdir(parents=True)
    (history / f"{native_id}.db").touch()
    tracker_sessions.record_session(
        kind="antigravity", project_path=str(tmp_path), project_name="repo", summary="Existing conversation",
        tmux_name=tmux_name, session_id=bookmark, runtime_session_id=native_id,
        launch_command=["antigravity-acc", "-i", "original prompt"],
        tracker_executable="agent-command-center", root=root,
    )
    before = tracker_sessions.get_session(bookmark, root=root)
    panes = {tmux_name} if live else set()
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", panes.__contains__)
    create = Mock(side_effect=lambda name, *_: panes.add(name) or 0)
    spawn = Mock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _: [])
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", spawn)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_title_reassert", Mock())
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", Mock())
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", Mock())
    for selector in ("antigravity:" + bookmark, "antigravity:bad-id", "codex:" + bookmark, "vibe:" + bookmark):
        monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", selector)
        args = tracker.parse_args(["sessions", "restore"])
        assert args.func(args) == 0, selector
        spawn.assert_not_called()
        create.assert_not_called()
        assert "disabled" in capsys.readouterr().out, selector
        assert not tracker_sessions.restore_on_boot_enabled(), selector
        assert tracker_sessions.get_session(bookmark, root=root) == before, selector
    print(None)
