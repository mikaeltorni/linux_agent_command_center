"""Characterization tests for tracker project-context helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import tracker_project_context

from test_agent_tracker_runtime import load_tracker_module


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


def test_project_name_helpers_handle_paths_and_empty_values():
    """Project labels should preserve existing path and fallback behavior."""
    tracker = load_tracker_module()

    assert tracker.human_project_name("/repo/agent_command-center") == "Agent command center"
    assert tracker.project_folder_name("/repo/agent_command-center") == "agent_command-center"
    assert tracker.project_folder_name("") == "Project"


def test_task_description_helpers_normalize_supported_commands():
    """Task text should be normalized and extracted from known launch commands."""
    tracker = load_tracker_module()

    assert tracker.normalize_task_description("  fix\n  tests  ") == "fix tests"
    assert tracker.normalize_task_description(None) == ""
    assert tracker.task_description_from_command("codex  fix   tests") == "fix tests"
    assert tracker.task_description_from_command("codex 'unterminated") == "codex 'unterminated"


def test_clean_title_prompt_strips_raw_and_goal_markers():
    """Title helpers must drop harness /goal and legacy RAW: without touching /goalie."""
    assert tracker_project_context.clean_title_prompt("  /goal fix console title  ") == (
        "fix console title"
    )
    assert tracker_project_context.clean_title_prompt("RAW:/goal fix console title") == (
        "fix console title"
    )
    assert tracker_project_context.clean_title_prompt("RAW:plain prompt") == "plain prompt"
    assert tracker_project_context.clean_title_prompt("/goal") == ""
    assert tracker_project_context.clean_title_prompt("/goalie rename") == "/goalie rename"
    assert tracker_project_context.clean_title_prompt(None) == ""
    assert tracker_project_context.normalize_task_description("/goal do the thing") == (
        "do the thing"
    )


def test_build_window_title_strips_goal_prefix_from_ai_segment(monkeypatch):
    """Console auto-/goal prompts must not put /goal into the Kitty AI segment."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "phrase_automation")
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "phrase_automation",
    )
    title = tracker_project_context.build_window_title(
        "/goal fix console title",
        "/home/mk/projects/phrase_automation",
    )
    assert title == "fix console title - no worktree"
    assert not title.startswith("RAW:")
    assert not title.startswith("/goal")


def test_prompt_title_preserves_context_and_maximum_length(monkeypatch):
    """Prompt titles should retain project context while staying within 255 characters."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker_project_context, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker_project_context, "git_summary_for_project", lambda path="": "main")

    title = tracker_project_context.prompt_title_with_git_context("x" * 300, "/repo/example")

    assert title.endswith(" · Project X · main")
    assert len(title) == 257


def test_completion_message_uses_default_project_name():
    """Commit completion text should retain its existing default."""
    tracker = load_tracker_module()

    assert tracker.completion_message_for_project("") == "Agent Command Center commit complete"


def test_test_run_message_is_project_aware():
    """Test-run announcement should append 'test' to the project name."""
    tracker = load_tracker_module()

    assert tracker.test_run_message_for_project("Agent command center") == "Agent command center test"
    assert tracker.test_run_message_for_project("") == "Agent Command Center test"


def test_build_window_title_composes_ai_and_worktree(monkeypatch):
    """Kitty titles must read ``AI - worktree``: no project segment at all."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "agent_command_center")
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "agent_command_center-wt-title-proj-worktree",
    )

    title = tracker_project_context.build_window_title(
        "fix the login bug", "/repo/agent_command_center-wt-title-proj-worktree"
    )
    assert title == (
        "fix the login bug - agent_command_center-wt-title-proj-worktree"
    )
    assert " - agent_command_center - " not in title


def test_build_window_title_omits_branch_even_when_branch_lookup_works(monkeypatch):
    """The branch segment is gone: the worktree name replaces it entirely."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "repo")
    monkeypatch.setattr(tracker_project_context, "git_worktree_root_name", lambda path: "repo-wt-task")
    monkeypatch.setattr(
        tracker_project_context, "git_branch_for_path", lambda path="": "task-branch"
    )

    title = tracker_project_context.build_window_title("do a thing", "/repo/repo-wt-task")
    assert "task-branch" not in title
    assert title == "do a thing - repo-wt-task"


def test_build_window_title_handles_empty_prompt_and_fallbacks(monkeypatch):
    """An empty prompt falls back to a generic AI label; missing Git uses defaults."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: None)
    monkeypatch.setattr(tracker_project_context, "git_worktree_root_name", lambda path: None)

    title = tracker_project_context.build_window_title("", "/repo/some-dir")
    # Same basename for project and worktree → explicit "no worktree" placeholder.
    assert title == "Agent - no worktree"


def test_build_window_title_uses_no_worktree_on_main_checkout(monkeypatch):
    """Main-checkout sessions must not show ``project - project`` as a fake WT."""
    monkeypatch.setattr(
        tracker_project_context, "git_repo_root_name", lambda path: "phrase_automation"
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "phrase_automation",
    )

    title = tracker_project_context.build_window_title(
        "Show unpushed git commits",
        "/home/mk/projects/phrase_automation",
        worktree_path="/home/mk/projects/phrase_automation",
    )
    assert title == "Show unpushed git commits - no worktree"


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
    run = tracker_project_context.subprocess.run
    commands = []

    def without_history(command, **kwargs):
        commands.append(command)
        return run(command, **kwargs)

    monkeypatch.setattr(tracker_project_context.subprocess, "run", without_history)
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
