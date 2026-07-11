#!/usr/bin/env python3
"""Tests for resolving a resumed agent session's active Git worktree."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import session_worktree
import tracker_sessions


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "installation_scripts"
    worktree = repo.parent / "actual_worktree"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Tests")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "--quiet", "-m", "seed")
    _git(repo, "worktree", "add", "--quiet", "-b", "actual_worktree", str(worktree), "HEAD")
    return repo, worktree


def test_latest_worktree_uses_latest_tool_call_directory(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(
            [
                json.dumps({"type": "session_meta", "payload": {"cwd": str(repo)}}),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": (
                                'tools.exec_command({cmd: "git status", '
                                f'workdir: "{worktree}"}})'
                            ),
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        "session", str(repo), str(codex_home)
    ) == str(worktree.resolve())


def test_latest_worktree_falls_back_to_project_when_no_linked_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        json.dumps(
            {
                "type": "response_item",
                "payload": {"input": 'workdir: "/tmp/unrelated"'},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        "session", str(repo), str(codex_home)
    ) == str(repo.resolve())


def test_codex_restore_command_selects_worktree_explicitly():
    entry = {
        "kind": "codex",
        "launch_command": ["/bin/codex", "--yolo", "/goal hello"],
    }
    assert tracker_sessions.build_restore_command(
        entry,
        runtime_session_id="session-123",
        worktree_path="/repo/actual_worktree",
    ) == [
        "/bin/codex",
        "--yolo",
        "--cd",
        "/repo/actual_worktree",
        "resume",
        "session-123",
    ]


def test_session_restore_context_updates_codex_metadata_to_worktree(tmp_path):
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

    assert restore_path == str(worktree.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_PATH"] == str(worktree.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_NAME"] == "actual_worktree"
