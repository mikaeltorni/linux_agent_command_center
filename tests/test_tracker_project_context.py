"""Characterization tests for tracker project-context helpers."""

from __future__ import annotations

import tracker_project_context

from test_agent_tracker_runtime import load_tracker_module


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
    assert tracker.task_description_from_command("kilo run 'fix tests'") == "fix tests"
    assert tracker.task_description_from_command("codex 'unterminated") == "codex 'unterminated"


def test_prompt_title_preserves_context_and_maximum_length(monkeypatch):
    """Prompt titles should retain project context while staying within 255 characters."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker_project_context, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker_project_context, "git_summary_for_project", lambda path="": "main")

    title = tracker.prompt_title_with_git_context("x" * 300, "/repo/example")

    assert title.endswith(" · Project X · main")
    assert len(title) == 257


def test_completion_message_uses_default_project_name():
    """Commit completion text should retain its existing default."""
    tracker = load_tracker_module()

    assert tracker.completion_message_for_project("") == "Agent Command Center commit complete"


def test_test_run_message_is_project_aware():
    """Test-run announcement should use the fixed OpenRouter marker phrase."""
    tracker = load_tracker_module()

    assert tracker.test_run_message_for_project("Agent command center") == "OPENROUTER API SUMMARY testing"
    assert tracker.test_run_message_for_project("") == "OPENROUTER API SUMMARY testing"
