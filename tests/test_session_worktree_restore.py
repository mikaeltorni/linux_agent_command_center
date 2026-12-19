"""test_session_worktree checks: restore scenarios (split from tests/test_session_worktree.py)."""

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


def test_codex_restore_command_selects_default_project_explicitly():
    entry = {
        "kind": "codex",
        "launch_command": ["/bin/codex", "--yolo", "/goal hello"],
    }
    assert tracker_sessions.build_restore_command(
        entry,
        runtime_session_id="session-123",
        resume_path="/repo/default_project",
    ) == [
        "/bin/codex",
        "--yolo",
        "--cd",
        "/repo/default_project",
        "resume",
        "session-123",
    ]


def test_session_restore_context_ignores_stale_codex_worktree(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        json.dumps(
            {
                "type": "response_item",
                "payload": {"input": f'workdir: "{worktree}"'},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    entry = {
        "kind": "codex",
        "project_path": str(repo),
        "launch_env": {"CODEX_HOME": str(codex_home), "CODEX_AGENT_PROJECT_NAME": "installation_scripts"},
    }

    restore_path, restore_env = tracker_sessions.session_restore_context(entry, "session")

    assert restore_path == str(repo.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_PATH"] == str(repo.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_NAME"] == "installation_scripts"
