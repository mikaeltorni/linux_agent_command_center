"""Shared helpers, fixtures, and constants for the test_acc_model_status_bar test modules.

Split out of tests/test_acc_model_status_bar.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def isolate_project_metadata(monkeypatch):
    """Start each case with fresh project metadata and no desktop notes file."""
    import acc_model_status_bar

    monkeypatch.setattr(acc_model_status_bar, "_PROJECT_CACHE", {})
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)


def _status_rows() -> list[dict[str, object]]:
    return [
        {
            "key": "1",
            "kind": "claude",
            "phase": "RUNNING",
            "phase_reason": "in-flight-footer",
            "tmux_name": "acc-claude-1",
            "active_turn": True,
        },
        {"key": "2", "kind": "claude", "phase": "WAITING", "tmux_name": "acc-claude-2"},
        {"key": "3", "kind": "codex", "phase": "DONE", "tmux_name": "acc-codex-1"},
    ]


def _registry_rows() -> list[dict[str, object]]:
    return [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_name": "agent_command_center",
            "project_path": "/tmp/does-not-exist",
            "launch_env": {"CODEX_AGENT_MODEL_NAME": "Claude Opus 5", "CODEX_AGENT_INSTANCE": "2"},
        },
        {"id": "s3", "tmux_name": "acc-codex-1", "summary": "", "project_name": "phrase_automation"},
    ]


def _codex_multi_worktree_rows(tmp_path, session_id: str):
    """Build status/registry rows whose transcript names two sibling worktrees."""
    from test_session_worktree import (
        _other_repo_with_worktree,
        _repo_with_worktree,
        _write_codex_workdir_rollout,
    )

    repo, first = _repo_with_worktree(tmp_path)
    _, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, session_id, first, second)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit two repos",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    return rows, registry, first, second


def _notes_document() -> dict[str, object]:
    return {
        "projects": [
            {
                "name": "ACC",
                "label": "ACC",
                "path": "/tmp/acc-projects/agent_command_center",
                "workspace": 5,
            },
            {
                "name": "PhraseAutomation",
                "label": "PHA",
                "path": "/tmp/acc-projects/phrase_automation",
                "workspace": 4,
            },
            {"name": "NoWorkspace", "path": "/tmp/acc-projects/other"},
        ]
    }


def _workspace_registry_rows(notes_file: Path) -> list[dict[str, object]]:
    return [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_path": f"/tmp/acc-projects/.worktrees/agent_command_center-wt-feat-model-status-bar",
            "launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(notes_file)},
        },
        {
            "id": "s3",
            "tmux_name": "acc-codex-1",
            "summary": "Notes menu",
            "project_path": "/tmp/acc-projects/phrase_automation",
            "launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(notes_file)},
        },
    ]
