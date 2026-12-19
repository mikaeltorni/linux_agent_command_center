"""test_acc_model_status_bar checks: worktrees scenarios (split from tests/test_acc_model_status_bar.py)."""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)


def test_vibe_native_attachments_render_on_the_afk_card(tmp_path, monkeypatch):
    """Render the current Vibe turn and its native attachments on the AFK card.

    Parameters: tmp_path - isolated tracker and Vibe state; monkeypatch - desktop graphics override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock
    import acc_afk_indicator

    monkeypatch.setattr(acc_afk_indicator, "tk", MagicMock())

    name = "acc-vibe-native-images"
    home = tmp_path / "vibe"
    journal = home / "logs/session/unified/native/journal/0000000000000001.jsonl"
    journal.parent.mkdir(parents=True)
    row = {"tmux_name": name, "kind": "vibe", "phase": "RUNNING", "active_turn": True}
    registry = {"id": "session", "tmux_name": name, "kind": "vibe", "runtime_session_id": "native",
                "copy_prompt": "Goal: check this screenshot", "launch_env": {"VIBE_HOME": str(home)}}
    attachment = {"type": "resource", "resource": {
        "uri": "file:///tmp/private-screenshot.png", "mimeType": "image/png", "blob": "aW1hZ2U="}}
    other_resource = {"type": "resource", "resource": {"uri": "file:///tmp/notes", "mimeType": "text/plain"}}
    enriched = ("Goal: check this screenshot\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n- @/tmp/private-screenshot.png")
    cases = (
        ([{"type": "text", "text": enriched}, attachment, other_resource], "goal", "🖼 1 check this screenshot"),
        ([attachment, {"type": "image", "mimeType": "image/jpeg", "data": "aW1hZ2U="}], "prompt", "🖼 1,2"),
        ([{"type": "text", "text": "next prompt"}], "prompt", "next prompt"),
    )
    for content, kind, expected in cases:
        command = {"type": "user_message", "content": content}
        event = {"type": "core_input", "payload": {"input": {"command": command}}}
        with journal.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
        build = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
        bar = read_model_status_payload(tmp_path / PAYLOAD_FILENAME)
        assert build["providers"] == bar["providers"]
        card = acc_afk_indicator.workspace_snapshot({"entries": [row]}, bar, {})["entries"][0]
        assert card["session_context"] == {"kind": kind, "text": expected}
        assert card["goal_active"] is (kind == "goal")
        canvas = MagicMock()
        canvas.winfo_width.return_value = 2400
        canvas.winfo_height.return_value = 1200
        acc_afk_indicator.draw_dashboard(canvas, {"entries": [card]})
        assert any(call.kwargs.get("text") == expected for call in canvas.create_text.call_args_list)
    print(None)


def test_payload_lists_vibe_session_worktrees_from_transcript(tmp_path, monkeypatch):
    """Vibe rows resolve linked worktrees from the Vibe journal/chunks.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _repo_with_worktree, _write_vibe_transcripts

    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-payload-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))
    rows = [
        {
            "key": "vibe-1",
            "kind": "vibe",
            "phase": "RUNNING",
            "tmux_name": "acc-vibe-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-vibe-1",
            "tmux_name": "acc-vibe-1",
            "kind": "vibe",
            "summary": "Write random code",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {"CODEX_HOME": str(vibe_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 1
    assert str(worktree.resolve()) in agent["worktrees"]
    print(None)


def test_payload_lists_antigravity_session_worktrees_from_transcript(tmp_path, monkeypatch):
    """Antigravity rows resolve linked worktrees from Antigravity transcript tool calls.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-payload-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix CLI window",
            "project_name": "linux_agent_command_center",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    antigravity = next(p for p in payload["providers"] if p["kind"] == "antigravity")
    agent = antigravity["agents"][0]
    assert agent["worktree_count"] == 1
    assert str(worktree.resolve()) in agent["worktrees"]
    print(None)


def test_antigravity_row_displays_transcript_worktree_and_branch(tmp_path, monkeypatch):
    """An Antigravity row without a pane probe shows the linked worktree branch, not the launch branch.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-display-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix missing worktree display",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    assert agent["branch"] != git_branch(str(repo))
    print(None)


def test_codex_row_displays_transcript_worktree_branch_without_probe(tmp_path):
    """A Codex row without a pane probe shows the rollout-resolved worktree branch.

    Parameters: tmp_path - isolated repo and Codex home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _repo_with_worktree, _write_codex_workdir_rollout

    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cx-display-1", worktree)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit one repo",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "cx-display-1",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_prefers_live_linked_pane_over_transcript(tmp_path):
    """A pane cwd inside a linked worktree outranks the transcript-resolved worktree.

    Parameters: tmp_path - isolated repo and Codex home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _add_worktree, _repo_with_worktree, _write_codex_workdir_rollout

    repo, first = _repo_with_worktree(tmp_path)
    second = _add_worktree(repo, "second_task")
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cx-probe-1", first, second)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit two worktrees",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "cx-probe-1",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(
        rows, registry, now=NOW, worktree_for=lambda name: str(first)
    )
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(first)
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_main_pane_does_not_mask_transcript(tmp_path, monkeypatch):
    """A pane still on the main checkout must not hide the transcript worktree.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-main-pane-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix missing worktree display",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(
        rows, registry, now=NOW, worktree_for=lambda name: str(repo)
    )
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_falls_back_to_project_path_without_runtime_id():
    """A session without a native runtime id keeps the launch checkout as worktree.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"key": "1", "kind": "codex", "phase": "RUNNING", "tmux_name": "acc-codex-9"}]
    registry = [
        {
            "id": "s9",
            "tmux_name": "acc-codex-9",
            "kind": "codex",
            "summary": "No runtime id",
            "project_name": "agent_command_center",
            "project_path": "/tmp/acc-projects/agent_command_center",
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == "/tmp/acc-projects/agent_command_center"
    assert agent["branch"] == ""
    print(None)
