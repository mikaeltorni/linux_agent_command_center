"""Characterization tests for tracker project-context helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import tracker_project_context


def _git(cwd, *args: str) -> None:
    """Run one isolated Git setup command for project-root tests."""
    subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )


def test_default_project_root_maps_linked_worktree_to_primary_checkout(tmp_path):
    """Resume launches must leave old task worktrees for the primary checkout."""
    project = tmp_path / "example_project"
    worktree = tmp_path / ".worktrees" / "example_project-wt-old-task"
    project.mkdir()
    _git(project, "init", "--quiet")
    _git(project, "config", "user.email", "tests@example.invalid")
    _git(project, "config", "user.name", "Tests")
    (project / "README.md").write_text("seed\n", encoding="utf-8")
    _git(project, "add", "README.md")
    _git(project, "commit", "--quiet", "-m", "seed")
    worktree.parent.mkdir()
    _git(project, "worktree", "add", "--quiet", "-b", "old-task", str(worktree))
    (worktree / "src").mkdir()

    assert tracker_project_context.default_project_root(str(worktree / "src")) == str(
        project.resolve()
    )


def linked_worktree(folder: Path, repo: str, worktree: str) -> Path:
    """Create a repository with one linked worktree.

    Parameters: folder - parent folder; repo - repository name; worktree - worktree name.
    Returns: the worktree path.
    """
    print(f"folder={folder} repo={repo} worktree={worktree}")
    _seed_repo(folder / repo)
    result = folder / worktree
    _git(folder / repo, "worktree", "add", "--quiet", "-b", "task-branch", str(result))
    print(result)
    return result


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("/repo/agent_command-center", "Agent command center"),
        ("/repo/agent__x/", "Agent x"),
        ("écran", "Écran"),
        ("--", "Project"),
        ("", "Project"),
        ("/", "/"),
    ],
)
def test_project_name(path, name):
    """A path becomes capitalized words, with a name for blank input.

    Parameters: path - project path; name - expected words.
    Returns: None.
    """
    print(f"path={path} name={name}")
    assert tracker_project_context.human_project_name(path) == name
    print(None)


@pytest.mark.parametrize(
    ("command", "task"),
    [
        ("codex  fix  tests", "fix tests"),
        ("/usr/bin/QWEN 'fix  it' \"now\"", "fix it now"),
        ("codex 'unterminated", "codex 'unterminated"),
        ("codex", "codex"),
        ("claude fix tests", "claude fix tests"),
        ("  ", ""),
    ],
)
def test_task_from_command(command, task):
    """Only known agent names are removed, and broken quotes keep the command.

    Parameters: command - launch command; task - expected text.
    Returns: None.
    """
    print(f"command={command} task={task}")
    assert tracker_project_context.task_description_from_command(command) == task
    print(None)


@pytest.mark.parametrize(
    ("prompt", "text"),
    [
        (" /goal fix console title ", "fix console title"),
        ("RAW:/goal fix console title", "fix console title"),
        ("RAW:plain prompt", "plain prompt"),
        ("  fix\n  tests  ", "fix tests"),
        ("/goal", ""),
        ("/goalie rename", "/goalie rename"),
        (None, ""),
    ],
)
def test_clean_title_prompt(prompt, text):
    """Markers and spare spaces are removed, but similar words stay.

    Parameters: prompt - typed prompt; text - expected text.
    Returns: None.
    """
    print(f"prompt={prompt} text={text}")
    assert tracker_project_context.clean_title_prompt(prompt) == text
    print(None)


def test_prompt_title_shows_project_and_branch(tmp_path):
    """Titles end with the project and its branch, and stay within the limit.

    Parameters: tmp_path - parent folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    worktree = linked_worktree(tmp_path, "project-X", "wt")
    title = tracker_project_context.prompt_title_with_git_context
    assert title("fix  tests", str(tmp_path / "project-X")) == "fix tests · Project X · master"
    assert title("", str(worktree)) == "Wt · task-branch"
    _git(worktree, "checkout", "--quiet", "--detach")
    assert title("fix", str(worktree)) == "fix · Wt · detached"
    assert title("fix", str(tmp_path)).startswith("fix · Test prompt title")
    long = title("x" * 300, str(tmp_path / "project-X"))
    assert long.endswith("x... · Project X · master")
    assert len(long) == 257
    print(None)


@pytest.mark.parametrize(
    ("name", "message"),
    [("", "Agent Command Center commit complete"), ("Project X", "Project X commit complete")],
)
def test_completion_message(name, message):
    """A blank project name falls back to this repository.

    Parameters: name - project name; message - expected speech.
    Returns: None.
    """
    print(f"name={name} message={message}")
    assert tracker_project_context.completion_message_for_project(name) == message
    print(None)


def test_window_title_names_only_linked_worktrees(tmp_path):
    """A title shows the linked worktree but not its branch or repository.

    Parameters: tmp_path - parent folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    worktree = str(linked_worktree(tmp_path, "repo", "repo-wt-task"))
    repo = str(tmp_path / "repo")
    title = tracker_project_context.build_window_title
    assert title("RAW:/goal fix it", worktree) == "fix it - repo-wt-task"
    assert title("fix it", repo, worktree_path=worktree) == "fix it - repo-wt-task"
    assert title("fix it", repo) == "fix it - no worktree"
    assert title("fix it", repo, worktree_path=repo) == "fix it - no worktree"
    assert title("", str(tmp_path / "missing")) == "Agent - no worktree"
    assert title("fix it", "~") == "fix it - no worktree"
    assert title("x" * 121, repo) == "x" * 120 + "... - no worktree"
    print(None)


def test_project_root_outside_a_plain_checkout(tmp_path):
    """Submodules and folders outside Git keep their own path.

    Parameters: tmp_path - parent folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    _seed_repo(tmp_path / "library")
    _seed_repo(tmp_path / "app")
    _git(
        tmp_path / "app", "-c", "protocol.file.allow=always",
        "submodule", "--quiet", "add", str(tmp_path / "library"), "module",
    )
    root = tracker_project_context.default_project_root
    assert root(str(tmp_path / "app" / "module")) == str(tmp_path / "app" / "module")
    assert root(str(tmp_path / "missing")) == str(tmp_path / "missing")
    assert root(str(tmp_path)) == str(tmp_path)
    print(None)


def _seed_repo(root) -> None:
    """Create a one-commit repo on ``master`` for linked-worktree title tests."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "--quiet", "--initial-branch", "master")
    _git(root, "config", "user.email", "tests@example.invalid")
    _git(root, "config", "user.name", "Tests")
    (root / "base.txt").write_text("base\n", encoding="utf-8")
    _git(root, "add", "base.txt")
    _git(root, "commit", "--quiet", "-m", "base")


def _commit(root, name: str) -> None:
    """Add one file commit so branches diverge by a countable amount."""
    (root / name).write_text(name, encoding="utf-8")
    _git(root, "add", name)
    _git(root, "commit", "--quiet", "-m", name)


def test_session_title_has_no_commit_counters_or_history_queries(tmp_path, monkeypatch):
    """Unmerged commits must not add counters or trigger Git history scans."""
    import tracker_sessions

    repo = tmp_path / "repo"
    _seed_repo(repo)
    worktree = tmp_path / "repo_fix-task"
    _git(repo, "worktree", "add", "-b", "fix/task", str(worktree))
    _commit(worktree, "one.txt")
    run = subprocess.run
    commands = []

    def without_history(command, **kwargs):
        commands.append(command)
        return run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", without_history)
    assert tracker_sessions.session_window_title({
        "summary": "Draft state detection", "project_path": str(worktree),
    }) == "Draft state detection - repo_fix-task"
    assert not any("cherry" in command for command in commands)


def test_session_title_marks_multiple_linked_worktrees(tmp_path, monkeypatch):
    from test_session_worktree import (
        _other_repo_with_worktree,
        _repo_with_worktree,
        _write_codex_workdir_rollout,
    )

    import tracker_sessions

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    repo, first = _repo_with_worktree(tmp_path)
    _, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "title-multi", first, second)
    title = tracker_sessions.session_window_title(
        {
            "summary": "Task",
            "project_path": str(repo),
            "kind": "codex",
            "runtime_session_id": "title-multi",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    )
    assert "·2" in title
    assert title.endswith(" ·2")
    assert Path(second).name in title


def test_session_title_omits_mark_for_one_worktree(tmp_path, monkeypatch):
    from test_session_worktree import _repo_with_worktree, _write_codex_workdir_rollout

    import tracker_sessions

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "title-one", worktree)
    title = tracker_sessions.session_window_title(
        {
            "summary": "Task",
            "project_path": str(repo),
            "kind": "codex",
            "runtime_session_id": "title-one",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    )
    assert "·" not in title
    assert Path(worktree).name in title
