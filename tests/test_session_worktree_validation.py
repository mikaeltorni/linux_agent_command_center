"""test_session_worktree checks: validation scenarios (split from tests/test_session_worktree.py)."""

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


def test_linked_worktree_root_rejects_non_worktree_git_file(tmp_path):
    """A submodule-style ``.git`` file must not masquerade as a worktree root."""
    candidate = tmp_path / "nested-repository"
    gitdir = tmp_path / "main" / ".git" / "modules" / "nested-repository"
    candidate.mkdir()
    gitdir.mkdir(parents=True)
    (candidate / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")

    assert session_worktree.linked_worktree_root(candidate) == ""


def test_linked_worktree_root_skips_unreadable_git_marker(tmp_path, monkeypatch):
    """Permission denied on a parent ``.git`` must not abort the walk."""
    nested = tmp_path / "docker" / "overlay" / "abc"
    nested.mkdir(parents=True)
    marker = tmp_path / "docker" / ".git"
    marker.write_text("gitdir: /nope\n", encoding="utf-8")
    real_is_dir = session_worktree.Path.is_dir

    def fake_is_dir(self):
        if Path(self) == marker:
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(session_worktree.Path, "is_dir", fake_is_dir)
    assert session_worktree.linked_worktree_root(nested) == ""


def test_scan_survives_unreadable_docker_git_and_keeps_real_worktree(tmp_path, monkeypatch):
    """A tool path under an unreadable ``.git`` must not hide a real worktree."""
    repo, worktree = _repo_with_worktree(tmp_path)
    docker = tmp_path / "docker" / "overlay" / "layer"
    docker.mkdir(parents=True)
    marker = tmp_path / "docker" / ".git"
    marker.write_text("gitdir: /nope\n", encoding="utf-8")
    real_is_dir = session_worktree.Path.is_dir

    def fake_is_dir(self):
        if Path(self) == marker:
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(session_worktree.Path, "is_dir", fake_is_dir)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "docker-mix", docker, worktree)
    assert session_worktree.linked_worktrees_for_kind(
        "codex", "docker-mix", str(repo), str(codex_home)
    ) == [str(worktree.resolve())]
