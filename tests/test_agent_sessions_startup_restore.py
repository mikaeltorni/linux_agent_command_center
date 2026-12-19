"""test_agent_sessions checks: startup_restore scenarios (split from tests/test_agent_sessions.py)."""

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
