"""test_acc_model_status_bar checks: workspace scenarios (split from tests/test_acc_model_status_bar.py)."""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)


def test_canonical_repo_path_maps_worktree_back_to_checkout():
    from acc_model_status_bar import canonical_repo_path

    assert (
        canonical_repo_path("/home/mk/projects/.worktrees/agent_command_center-wt-feat-x")
        == "/home/mk/projects/agent_command_center"
    )
    assert canonical_repo_path("/home/mk/projects/phrase_automation") == "/home/mk/projects/phrase_automation"
    assert canonical_repo_path("") == ""


def test_resolve_workspace_matches_ancestors_and_worktrees():
    from acc_model_status_bar import resolve_workspace

    mapping = {"/tmp/acc-projects/agent_command_center": 5}
    assert resolve_workspace("/tmp/acc-projects/agent_command_center/scripts", mapping) == 5
    assert resolve_workspace("/tmp/acc-projects/.worktrees/agent_command_center-wt-a", mapping) == 5
    assert resolve_workspace("/tmp/acc-projects/unknown", mapping) is None


def test_payload_tags_agents_with_notes_project_metadata(tmp_path, monkeypatch):
    """Check the public task clock behavior.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_model_status_bar import build_model_status_payload as build

    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    notes_file = tmp_path / "notes.json"
    notes_file.write_text(json.dumps(_notes_document()), encoding="utf-8")

    payload = build(_status_rows(), _workspace_registry_rows(notes_file), now=NOW)
    by_tmux = {
        agent["tmux_name"]: agent
        for provider in payload["providers"]
        for agent in provider["agents"]
    }
    assert by_tmux["acc-claude-1"]["workspace"] == 5
    assert by_tmux["acc-claude-1"]["project_tag"] == "ACC"
    assert by_tmux["acc-codex-1"]["workspace"] == 4
    assert by_tmux["acc-codex-1"]["project_tag"] == "PHA"
    # Agents without a registry entry stay untagged rather than guessing.
    assert by_tmux["acc-claude-2"]["workspace"] == 0
    assert by_tmux["acc-claude-2"]["project_tag"] == ""
    plain = render_plain(payload)
    assert "ACC --:--" in plain
    assert "PHA DONE" in plain
    assert "W5 " not in plain
    print(None)


def test_workspace_map_is_cached_until_the_notes_file_changes(tmp_path, monkeypatch):
    import acc_model_status_bar as mod

    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    notes_file = tmp_path / "notes.json"
    notes_file.write_text(json.dumps(_notes_document()), encoding="utf-8")
    rows = _workspace_registry_rows(notes_file)

    assert mod.workspace_map_for_registry(rows)["/tmp/acc-projects/phrase_automation"] == 4
    reads: list[str] = []
    original = Path.read_text

    def _counting_read_text(self, *args, **kwargs):
        reads.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _counting_read_text)
    mod.workspace_map_for_registry(rows)
    assert reads == []


def test_workspace_map_survives_a_missing_or_broken_notes_file(tmp_path, monkeypatch):
    import acc_model_status_bar as mod

    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert mod.workspace_map_for_registry([{"launch_env": {"KBW_NOTES_FILE": str(broken)}}]) == {}
    missing = tmp_path / "missing.json"
    assert mod.workspace_map_for_registry([{"launch_env": {"KBW_NOTES_FILE": str(missing)}}]) == {}


def test_catalog_field_priority_and_refresh(tmp_path, monkeypatch):
    """Keep earlier fields while later catalogs fill gaps and invalidate stale cache entries.
    Parameters: tmp_path - isolated catalogs; monkeypatch - ambient catalog override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import acc_model_status_bar as bar

    ambient = tmp_path / "ambient.json"
    ambient.write_text(json.dumps({"projects": [{"path": "/p", "workspace": 3}]}))
    monkeypatch.setenv("KBW_NOTES_FILE", str(ambient))
    other = tmp_path / "other.json"
    rows = [{"launch_env": {"KBW_NOTES_FILE": str(other)}}] * 2
    for label in ("One", "Replacement"):
        other.write_text(json.dumps({"projects": [{"path": "/p", "workspace": 4, "label": label}]}))
        spaces, tags = bar.project_maps_for_registry(iter(rows))
        assert spaces["/p"] == 3
        assert bar.resolve_project_tag("/.worktrees/p/p_task/src", tags) == label
    print(None)


def test_agent_title_precedence_and_privacy(monkeypatch, capfd):
    """Call the window formatter only for real summaries and keep private titles out of logs.
    Parameters: monkeypatch - window description stub; capfd - captured diagnostics.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capfd={capfd}")
    import acc_model_status_bar as bar

    monkeypatch.setattr(bar, "window_title_description", lambda text: "shared " + text)
    for summary, label, project, expected in [
        (" private task ", "Label", "Project", "shared private task"),
        ("(codex)", " A\n B ", "Project", "A B"),
        ("", "", "P" * 150, "P" * 139 + "…"),
        ("", "", "", "(codex)"),
    ]:
        row = {"summary": summary, "launch_env": {"ACC_LABEL": label, "SECRET": "private key"},
               "project_name": project}
        assert bar.agent_title(row, "codex") == expected
    assert "private key" not in "".join(capfd.readouterr())
    print(None)
