"""test_session_worktree checks: marks scenarios (split from tests/test_session_worktree.py)."""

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


def test_worktree_count_mark_requires_two_linked_roots():
    assert session_worktree.worktree_count_mark(0) == ""
    assert session_worktree.worktree_count_mark(1) == ""
    assert session_worktree.worktree_count_mark(2) == "·2"
    assert session_worktree.worktree_count_mark(3) == "·3"
    assert session_worktree.with_worktree_count_mark("repo_feat-one", 1) == "repo_feat-one"
    assert session_worktree.with_worktree_count_mark("repo_feat-one", 2) == "repo_feat-one ·2"


def test_session_remembers_all_tool_worktrees_across_repositories(tmp_path):
    repo, first = _repo_with_worktree(tmp_path)
    _other_repo, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "multi-repo", first, second)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "multi-repo", str(repo), str(codex_home)
    )
    assert roots == sorted((str(first.resolve()), str(second.resolve())))
    assert session_worktree.worktree_count_mark(len(roots)) == "·2"
    assert session_worktree.latest_worktree_for_kind(
        "codex", "multi-repo", str(repo), str(codex_home)
    ) == str(second.resolve())


def test_one_worktree_session_has_no_count_mark(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "one-tree", worktree)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "one-tree", str(repo), str(codex_home)
    )
    assert roots == [str(worktree.resolve())]
    assert session_worktree.worktree_count_mark(len(roots)) == ""


def test_main_checkout_session_has_no_count_mark(tmp_path):
    repo, _worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "main-only", repo)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "main-only", str(repo), str(codex_home)
    )
    assert roots == []
    assert session_worktree.worktree_count_mark(len(roots)) == ""


def test_linked_worktree_list_names_each_repo_and_worktree(tmp_path):
    repo, first = _repo_with_worktree(tmp_path)
    other_repo, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "list-multi", first, second)

    text = session_worktree.session_worktree_list_text(
        "codex", "list-multi", str(repo), str(codex_home)
    )
    assert repo.name in text
    assert other_repo.name in text
    assert first.name in text
    assert second.name in text
    assert str(first.resolve()) in text
    assert str(second.resolve()) in text
    assert text.count("\n") == 1


def test_linked_worktree_list_does_not_invent_rows(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "list-one", worktree)
    text = session_worktree.session_worktree_list_text(
        "codex", "list-one", str(repo), str(codex_home)
    )
    assert worktree.name in text
    assert text.count("\n") == 0
    empty = session_worktree.format_linked_worktree_list([])
    assert empty == ""
