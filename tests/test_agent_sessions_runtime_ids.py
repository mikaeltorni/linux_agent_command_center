"""test_agent_sessions checks: runtime_ids scenarios (split from tests/test_agent_sessions.py)."""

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
    _stub_wrapped_terminal,
    load_tracker_module,
)


def test_restore_session_rejects_resolver_pre_launch_runtime_id(monkeypatch, tmp_path):
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_SESSION_RUN", "1")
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
    """Verify detached capture for a wrapped agent launch.

    Parameters: monkeypatch - launch doubles; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}", file=sys.stderr)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    spawned: list[dict[str, str]] = []
    _stub_wrapped_terminal(monkeypatch)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_runtime_session_id_capture", lambda **kwargs: spawned.append(kwargs))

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
    print(None, file=sys.stderr)


def test_cmd_capture_runtime_session_id_persists_new_upstream_id(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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


@pytest.mark.parametrize("kind,selector", [("cline", "--id"), ("claude", "--resume")])
def test_restore_duplicate_explicit_conversation(tmp_path, monkeypatch, kind, selector):
    """Only the newest explicit bookmark may resume unless a peer is already live.
    Parameters: tmp_path - isolated registry; monkeypatch - stub pane operations;
        kind - provider; selector - provider's resume flag.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} selector={selector}")
    native = "4e2e5649-d6b0-4c36-ab62-9daabc0423a5"
    link = tmp_path / "alias"
    link.symlink_to(tmp_path, target_is_directory=True)
    for name, project in (("older", link), ("recent", tmp_path)):
        tracker_sessions.record_session(
            kind=kind, project_path=str(project), project_name="repo", summary=name,
            tmux_name=name, session_id=name, root=tmp_path,
            launch_command=[kind, selector, native], runtime_session_id=native,
        )
    opened = []
    live = set()
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live)
    monkeypatch.setattr(tracker_sessions, "_boot_continuation", lambda *args: ("", ""))
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session",
                        lambda name, path, argv: opened.append(name) or 0)
    options = dict(root=tmp_path, boot_restore=True, runtime_id_validator=lambda row, value: value == native)
    assert not tracker_sessions.restore_session("older", **options)
    live.add("older")
    assert not tracker_sessions.restore_session("recent", **options)
    live.clear()
    assert tracker_sessions.restore_session("recent", **options)
    assert opened == ["recent"]
    print(None)
