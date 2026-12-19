"""test_session_worktree checks: vibe scenarios (split from tests/test_session_worktree.py)."""

from __future__ import annotations
import json
import subprocess
from pathlib import Path
import pytest
import session_worktree
import tracker_sessions

from test_session_worktree_common import (
    _add_worktree,
    _codex_apply_patch_record,
    _codex_exec_command_record,
    _codex_exec_output_record,
    _codex_title_entry,
    _git,
    _grok_tool_call,
    _nested_instance_worktree,
    _other_repo_with_worktree,
    _repo_with_worktree,
    _write_antigravity_transcript,
    _write_codex_rollout,
    _write_codex_workdir_rollout,
    _write_vibe_transcripts,
)


def test_latest_worktree_for_kind_vibe_scans_journal_and_chunks(tmp_path, monkeypatch):
    """Vibe journal tool calls and chunk tool_call parts select the linked worktree.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(worktree.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == [str(worktree.resolve())]
    print(None)


def test_latest_worktree_for_kind_vibe_falls_back_to_main_checkout(tmp_path, monkeypatch):
    """A Vibe session without worktree evidence keeps the launch checkout.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, _worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-plain"
    root = vibe_home / "logs" / "session" / "unified" / session_id / "journal"
    root.mkdir(parents=True)
    (root / "0000000000000001.jsonl").write_text(
        json.dumps(
            {
                "type": "action_request",
                "payload": {
                    "kind": "tool",
                    "request": {
                        "call": {
                            "name": "file_system.bash",
                            "type": "function",
                            "arguments": {"command": f"cd {repo} && git status --short"},
                        }
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == []
    print(None)


def test_vibe_session_window_title_uses_linked_worktree(tmp_path, monkeypatch):
    """A vibe session title shows its transcript worktree instead of ``no worktree``.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-title-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    title = tracker_sessions.session_window_title(
        {
            "id": session_id,
            "kind": "vibe",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "summary": "Write random code",
            "launch_env": {"CODEX_HOME": str(vibe_home)},
        }
    )
    assert worktree.name in title
    assert "no worktree" not in title
    print(title)
