"""Characterization tests for tracker project-context helpers."""

from __future__ import annotations

import subprocess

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
    assert title == "fix console title - phrase_automation - no worktree"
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


def test_build_window_title_composes_ai_project_worktree(monkeypatch):
    """Kitty titles must read ``AI - project - worktree`` (worktree replaces branch)."""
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
        "fix the login bug - agent_command_center - "
        "agent_command_center-wt-title-proj-worktree"
    )


def test_build_window_title_omits_branch_even_when_branch_lookup_works(monkeypatch):
    """The branch segment is gone: the worktree name replaces it entirely."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "repo")
    monkeypatch.setattr(tracker_project_context, "git_worktree_root_name", lambda path: "repo-wt-task")
    monkeypatch.setattr(
        tracker_project_context, "git_branch_for_path", lambda path="": "task-branch"
    )

    title = tracker_project_context.build_window_title("do a thing", "/repo/repo-wt-task")
    assert "task-branch" not in title
    assert title == "do a thing - repo - repo-wt-task"


def test_build_window_title_handles_empty_prompt_and_fallbacks(monkeypatch):
    """An empty prompt falls back to a generic AI label; missing Git uses defaults."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: None)
    monkeypatch.setattr(tracker_project_context, "git_worktree_root_name", lambda path: None)

    title = tracker_project_context.build_window_title("", "/repo/some-dir")
    # Same basename for project and worktree → explicit "no worktree" placeholder.
    assert title == "Agent - some-dir - no worktree"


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
    assert title == (
        "Show unpushed git commits - phrase_automation - no worktree"
    )


def _seed_repo(root) -> None:
    """Create a one-commit repo on ``master`` for merge-count tests."""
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


def test_worktree_merge_counts_counts_unmerged_commits(tmp_path):
    """Commits with no equivalent on the primary branch are the UM number."""
    repo = tmp_path / "repo"
    _seed_repo(repo)
    _git(repo, "checkout", "--quiet", "-b", "feat/x")
    _commit(repo, "one.txt")
    _commit(repo, "two.txt")

    assert tracker_project_context.worktree_merge_counts(str(repo)) == (2, 0)


def test_worktree_merge_counts_is_zero_on_the_primary_branch(tmp_path):
    """A session sitting on the primary branch has nothing outstanding."""
    repo = tmp_path / "repo"
    _seed_repo(repo)

    assert tracker_project_context.worktree_merge_counts(str(repo)) == (0, 0)


def test_worktree_merge_counts_returns_none_outside_a_checkout(tmp_path):
    """Non-repository paths must degrade to "no segment", never raise."""
    plain = tmp_path / "not_a_repo"
    plain.mkdir()

    assert tracker_project_context.worktree_merge_counts(str(plain)) is None


def test_worktree_merge_counts_cannot_see_work_landed_by_a_merge_commit(tmp_path):
    """Regression guard for a documented blind spot, not an aspiration.

    After a normal merge commit the branch's commits become *ancestors* of the
    primary branch, so ``git cherry`` emits nothing and both counters read 0 --
    the merged work is invisible here. Answering "what landed?" needs a
    persisted pre-merge baseline, so this asserts the honest 0 rather than
    pretending the counter can attribute it.
    """
    repo = tmp_path / "repo"
    _seed_repo(repo)
    _git(repo, "checkout", "--quiet", "-b", "feat/z")
    _commit(repo, "one.txt")
    _git(repo, "checkout", "--quiet", "master")
    _git(repo, "merge", "--quiet", "--no-ff", "feat/z", "-m", "Merge feat/z")
    _git(repo, "checkout", "--quiet", "feat/z")

    assert tracker_project_context.worktree_merge_counts(str(repo)) == (0, 0)


def test_format_merge_counts_omits_zero_counters():
    """Zero counters are dropped so a clean worktree adds no title noise."""
    assert tracker_project_context.format_merge_counts((0, 0)) == ""
    assert tracker_project_context.format_merge_counts(None) == ""
    assert tracker_project_context.format_merge_counts((2, 0)) == " [UM 2]"
    assert tracker_project_context.format_merge_counts((0, 3)) == " [M 3]"
    assert tracker_project_context.format_merge_counts((2, 3)) == " [UM 2 M 3]"


def test_build_window_title_does_no_git_work_for_merge_counts_by_default(monkeypatch):
    """Title building must stay pure: no implicit Git call, no segment."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "repo")
    monkeypatch.setattr(
        tracker_project_context, "git_worktree_root_name", lambda path: "repo-wt-task"
    )

    def _explode(*args, **kwargs):
        raise AssertionError("build_window_title must not shell out to Git by default")

    monkeypatch.setattr(tracker_project_context, "worktree_merge_counts", _explode)

    title = tracker_project_context.build_window_title("do a thing", "/repo/repo-wt-task")
    assert title == "do a thing - repo - repo-wt-task"


def test_build_window_title_appends_explicit_merge_counts(monkeypatch):
    """Callers that already resolved the counts get them rendered verbatim."""
    monkeypatch.setattr(tracker_project_context, "git_repo_root_name", lambda path: "repo")
    monkeypatch.setattr(
        tracker_project_context, "git_worktree_root_name", lambda path: "repo-wt-task"
    )

    title = tracker_project_context.build_window_title(
        "do a thing", "/repo/repo-wt-task", merge_counts=(2, 1)
    )
    assert title == "do a thing - repo - repo-wt-task [UM 2 M 1]"
