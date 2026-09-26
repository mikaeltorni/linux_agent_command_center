"""Drive the shipped ``sessions worktrees`` list used by § then T."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import tracker_sessions
from test_session_worktree import (
    _other_repo_with_worktree,
    _repo_with_worktree,
    _write_codex_workdir_rollout,
)

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def _run_list(repo: Path, session_id: str, codex_home: Path) -> subprocess.CompletedProcess:
    """Invoke the installed tracker CLI for one session's worktree list."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts")}
    return subprocess.run(
        [
            sys.executable,
            str(TRACKER),
            "sessions",
            "worktrees",
            "--kind",
            "codex",
            "--runtime-id",
            session_id,
            "--project",
            str(repo),
            "--codex-home",
            str(codex_home),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(ROOT / "scripts"),
        env=env,
    )


def test_sessions_worktrees_cli_prints_both_repos_twice(tmp_path):
    repo, first = _repo_with_worktree(tmp_path)
    other_repo, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cli-multi", first, second)

    first_run = _run_list(repo, "cli-multi", codex_home)
    second_run = _run_list(repo, "cli-multi", codex_home)
    assert first_run.returncode == 0, first_run.stderr
    assert second_run.returncode == 0, second_run.stderr
    for result in (first_run, second_run):
        assert repo.name in result.stdout
        assert other_repo.name in result.stdout
        assert first.name in result.stdout
        assert second.name in result.stdout
        assert str(first.resolve()) in result.stdout
        assert str(second.resolve()) in result.stdout


def test_sessions_worktrees_cli_one_worktree_does_not_invent_rows(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cli-one", worktree)
    result = _run_list(repo, "cli-one", codex_home)
    assert result.returncode == 0, result.stderr
    assert worktree.name in result.stdout
    assert result.stdout.strip().count("\n") == 0


def test_worktree_list_overlay_runs_zenity(monkeypatch):
    calls: list[tuple[list[str], str]] = []

    monkeypatch.setattr(tracker_sessions, "gui_overlay_available", lambda: True)
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)

    def fake_run(cmd, **kwargs):
        calls.append((list(cmd), str(kwargs.get("input") or "")))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)
    tracker_sessions.show_worktree_list_overlay("installation_scripts  actual_worktree  /wt")
    assert calls
    assert calls[0][0][0] == "zenity"
    assert "--text-info" in calls[0][0]
    assert "installation_scripts  actual_worktree  /wt" in calls[0][1]
