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


@pytest.fixture
def closed_checkout(tmp_path):
    """Create a directory whose content the current user may not read.

    Parameters: tmp_path - temporary directory.
    Returns: a path below the closed directory.
    """
    print(f"tmp_path={tmp_path}")
    closed = tmp_path / "docker"
    (closed / "overlay").mkdir(parents=True)
    (closed / ".git").write_text("gitdir: /nope\n", encoding="utf-8")
    closed.chmod(0)
    print(closed)
    yield closed / "overlay"
    closed.chmod(0o755)
    print(None)


def test_linked_worktree_root_skips_unreadable_git_marker(closed_checkout):
    """Treat a closed directory as no checkout.

    Parameters: closed_checkout - path below a closed directory.
    Returns: None.
    """
    print(f"closed_checkout={closed_checkout}")
    assert session_worktree.linked_worktree_root(closed_checkout) == ""
    print(None)


def test_scan_survives_unreadable_docker_git_and_keeps_real_worktree(tmp_path, closed_checkout):
    """A tool path under a closed directory must not hide a real worktree.

    Parameters: tmp_path - temporary directory; closed_checkout - path below a closed directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} closed_checkout={closed_checkout}")
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "docker-mix", closed_checkout, worktree)
    assert session_worktree.linked_worktrees_for_kind(
        "codex", "docker-mix", str(repo), str(codex_home)
    ) == [str(worktree.resolve())]
    print(None)
