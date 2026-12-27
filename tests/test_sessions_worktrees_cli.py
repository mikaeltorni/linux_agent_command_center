"""Drive the shipped ``sessions worktrees`` list used by § then T."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import tracker_sessions
from test_session_worktree import (
    _add_worktree,
    _git,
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


def test_worktree_list_for_title_is_only_the_focused_session(tmp_path, monkeypatch):
    repo, first = _repo_with_worktree(tmp_path)
    _, second = _other_repo_with_worktree(tmp_path)
    stray_repo = tmp_path / "stray_repo"
    stray_repo.mkdir()
    _git(stray_repo, "init", "--quiet")
    _git(stray_repo, "config", "user.email", "tests@example.invalid")
    _git(stray_repo, "config", "user.name", "Tests")
    (stray_repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(stray_repo, "add", "README.md")
    _git(stray_repo, "commit", "--quiet", "-m", "seed")
    stray = _add_worktree(stray_repo, "stray_task")
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "focus-a", first, second)
    _write_codex_workdir_rollout(codex_home, "focus-b", stray)
    tracker_sessions.record_session(
        kind="codex",
        project_path=str(repo),
        project_name="installation_scripts",
        summary="Focused agent",
        tmux_name="acc-codex-a",
        session_id="sess-a",
        runtime_session_id="focus-a",
        launch_env={"CODEX_HOME": str(codex_home)},
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path=str(stray_repo),
        project_name="stray_repo",
        summary="Other agent",
        tmux_name="acc-codex-b",
        session_id="sess-b",
        runtime_session_id="focus-b",
        launch_env={"CODEX_HOME": str(codex_home)},
        root=tmp_path,
    )
    def _forbid_title_scan(*_args, **_kwargs):
        raise AssertionError("title match must not rescan session transcripts")

    monkeypatch.setattr(tracker_sessions, "session_window_title", _forbid_title_scan)
    monkeypatch.setattr(
        tracker_sessions, "resolve_transfer_session_by_window_title", _forbid_title_scan
    )
    text = tracker_sessions.worktree_list_text_for_title(
        "Focused agent - three trees", root=tmp_path
    )
    assert first.name in text
    assert second.name in text
    assert "stray_task" not in text
    assert text.count("\n") == 1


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


def test_all_worktrees_groups_nonempty_rows(monkeypatch, capsys):
    """Retain session order and skip empty worktree sections in the aggregate list.
    Parameters: monkeypatch - isolate worktree lookups; capsys - capture tracker output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    from test_agent_sessions_common import load_tracker_module

    tracker = load_tracker_module()
    args = tracker.parse_args(["sessions", "worktrees", "--all"])
    rows = [{"summary": "First", "body": "one"}, {"body": "   "}, {"id": "last", "body": "two"}]
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda: rows)
    monkeypatch.setattr(tracker_sessions, "worktree_list_text_for_entry", lambda row: row["body"])
    capsys.readouterr()
    assert tracker.cmd_sessions_worktrees(args) == 0
    assert capsys.readouterr().out == "First\none\n\nlast\ntwo\n"
    rows.clear()
    assert tracker.cmd_sessions_worktrees(args) == 0
    assert capsys.readouterr().out == "No linked worktrees.\n"
    print(None)
