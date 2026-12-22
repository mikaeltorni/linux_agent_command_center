"""test_session_worktree checks: codex_titles scenarios (split from tests/test_session_worktree.py)."""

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


@pytest.mark.parametrize("has_tool_evidence", [True, False])
def test_worktree_launch_keeps_assignment_after_pane_moves_to_main(
    tmp_path, monkeypatch, has_tool_evidence
):
    """Transferred forecast sessions launch in the same tree the scanner returns."""
    repo, worktree = _nested_instance_worktree(tmp_path, task="forecast")
    codex_home = tmp_path / "codex"
    session_id = "forecast-transfer-session"
    records = [_codex_exec_command_record("git status", str(repo))]
    if has_tool_evidence:
        records.insert(0, _codex_exec_command_record("git status", str(worktree)))
    _write_codex_rollout(codex_home, session_id, records)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "tmux_pane_cwd", lambda _name: str(repo))
    entry = _codex_title_entry(
        repo=worktree, session_id=session_id, codex_home=codex_home,
        summary="Update forecast data",
    )

    # Equality with project_path means a real linked tree here, even when
    # the scanner falls back to the launch directory before tool evidence.
    assert tracker_sessions._session_worktree_path(entry) == str(worktree)
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title
    assert "no worktree" not in title


def test_codex_cmd_nested_worktree_selects_title_when_workdir_stays_launch(
    tmp_path, monkeypatch
):
    """Live Codex shape: launch ``workdir`` plus ``cd $WT`` / apply-patch paths.

    Reconstructs the ``Remove rate limit notice`` record: ``custom_tool_call``
    ``workdir`` stays on the launch checkout while the exec ``cmd`` (and an
    apply-patch file path) name a nested live linked worktree. The composed
    Kitty/tmux title must use that worktree's basename, not ``no worktree``.
    """
    repo, worktree = _nested_instance_worktree(tmp_path)
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-nested-cmd-session"
    cmd = (
        f"WT={worktree}\n"
        'cd "$WT"\n'
        "pwd -P\n"
        "git status --short"
    )
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record(cmd, str(repo)),
            _codex_apply_patch_record(f"{worktree}/README.md"),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    resolved = session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    )
    assert resolved == str(worktree.resolve())

    title = tracker_sessions.session_window_title(
        _codex_title_entry(repo=repo, session_id=session_id, codex_home=codex_home)
    )
    assert worktree.name in title
    assert "no worktree" not in title


def test_codex_main_checkout_cmd_and_workdir_stay_no_worktree(
    tmp_path, monkeypatch
):
    """Tool activity confined to the primary checkout must keep ``no worktree``."""
    repo, worktree = _nested_instance_worktree(tmp_path)
    del worktree
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-main-only-session"
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record(
                f"cd {repo} && git status --short", str(repo)
            ),
            _codex_apply_patch_record(f"{repo}/README.md"),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        _codex_title_entry(
            repo=repo,
            session_id=session_id,
            codex_home=codex_home,
            summary="Stay on main checkout",
        )
    )
    assert "no worktree" in title


def test_codex_tool_output_worktree_listing_does_not_select_title(
    tmp_path, monkeypatch
):
    """``git worktree list`` stdout must not steal the title from tool inputs."""
    repo, listed = _nested_instance_worktree(
        tmp_path, instance="codex-account-2", task="listed-noise-worktree"
    )
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-output-noise-session"
    listing = (
        f"{repo}  abcdef0 [master]\n"
        f"{listed}  1234567 [fix/codex-account-2_listed-noise-worktree]\n"
    )
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record("git worktree list --porcelain", str(repo)),
            _codex_exec_output_record(listing),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        _codex_title_entry(
            repo=repo,
            session_id=session_id,
            codex_home=codex_home,
            summary="List worktrees only",
        )
    )
    assert listed.name not in title
    assert "no worktree" in title
