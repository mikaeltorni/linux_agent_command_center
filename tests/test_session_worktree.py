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


def test_latest_worktree_for_kind_claude_uses_transcript_cwd(tmp_path, monkeypatch):
    """Claude Code per-record cwd must select a linked worktree for titles."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-session-1"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "cwd": str(repo), "message": "start"}),
                json.dumps({"type": "assistant", "cwd": str(worktree), "message": "moved"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_latest_worktree_for_kind_grok_uses_validated_history_paths(tmp_path, monkeypatch):
    """Grok history absolute paths count only when they are linked worktrees."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    session_id = "grok-session-1"
    # Launch-dir key is URL-encoded in real stores; any single path segment works.
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "chat_history.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "content": f"see /tmp/not-a-worktree/file.py"}),
                # Two hits under the linked worktree so Grok frequency pick fires.
                json.dumps(
                    {
                        "role": "assistant",
                        "content": f"editing {worktree}/src/main.py now",
                    }
                ),
                json.dumps(
                    {
                        "role": "assistant",
                        "content": f"also {worktree}/src/util.py",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(worktree.resolve())


def test_latest_worktree_for_kind_ignores_unrelated_path_mentions(tmp_path, monkeypatch):
    """Incidental absolute paths outside linked worktrees must not hijack titles."""
    repo, worktree = _repo_with_worktree(tmp_path)
    del worktree  # only need the main repo linked set
    grok_home = tmp_path / "grok"
    session_id = "grok-noise"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "updates.jsonl").write_text(
        json.dumps({"text": "read /etc/passwd and /home/other/project/file"})
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())


def test_latest_worktree_prefers_non_main_over_later_main_paths(tmp_path, monkeypatch):
    """A later main-repo path must not demote an earlier linked worktree (Grok flap)."""
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "18" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": f'workdir: "{worktree}"',
                        },
                    }
                ),
                # Later chatter under the main checkout must not win.
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": f'workdir: "{repo}/src/main.py"',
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


def test_latest_worktree_for_kind_grok_prefers_frequent_non_main(tmp_path, monkeypatch):
    """Grok needs repeated non-main hits; a single worktree-list path is noise."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    session_id = "grok-sticky"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "chat_history.jsonl").write_text(
        "\n".join(
            [
                # One-off mention of the worktree (like ``git worktree list``).
                json.dumps({"content": f"listed {worktree}"}),
                # Lots of real activity under main → stay on main.
                json.dumps({"content": f"edit {repo}/a.py"}),
                json.dumps({"content": f"edit {repo}/b.py"}),
                json.dumps({"content": f"edit {repo}/c.py"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())

    # Repeated worktree paths win over main noise.
    (session_dir / "updates.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"content": f"{worktree}/src/a.py"}),
                json.dumps({"content": f"{worktree}/src/b.py"}),
                json.dumps({"content": f"{worktree}/src/c.py"}),
                json.dumps({"content": f"{repo}/README.md"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(worktree.resolve())
