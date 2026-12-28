"""test_acc_model_status_bar checks: payload scenarios (split from tests/test_acc_model_status_bar.py)."""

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


def test_payload_marks_multiple_session_worktrees(tmp_path):
    rows, registry, first, second = _codex_multi_worktree_rows(tmp_path, "payload-multi")
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 2
    assert str(first.resolve()) in agent["worktrees"]
    assert str(second.resolve()) in agent["worktrees"]
    assert "worktree_mark" not in agent
    text = render_plain(payload, now=NOW)
    assert "·" not in text


def test_payload_omits_mark_for_one_worktree_session(tmp_path):
    from test_session_worktree import _repo_with_worktree, _write_codex_workdir_rollout

    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "payload-one", worktree)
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
            "summary": "Edit one repo",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "payload-one",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 1
    assert "worktree_mark" not in agent
    assert "·" not in render_plain(payload, now=NOW)


def test_payload_groups_by_provider_and_counts_running():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    assert payload["total_live"] == 3
    assert payload["total_running"] == 1
    kinds = [provider["kind"] for provider in payload["providers"]]
    assert kinds == ["claude", "codex"]
    claude = payload["providers"][0]
    assert (claude["live"], claude["running"], claude["attention"]) == (2, 1, 1)
    assert claude["icon"] == "acc-provider-claude-symbolic"
    assert claude["agents"][0]["phase"] == "RUNNING"
    assert claude["agents"][0]["phase_reason"] == "in-flight-footer"
    assert claude["agents"][0]["title"] == "Add model status bar"
    assert claude["agents"][0]["model"] == "Claude Opus 5"
    assert claude["agents"][0]["instance"] == "2"


def test_agent_row_prefers_live_observed_model_over_launch_env():
    """Publish the model observed in the pane, not the launch-time env label.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"key": "1", "kind": "codex", "phase": "RUNNING", "tmux_name": "acc-codex-9", "active_turn": True}]
    registry = [
        {
            "id": "s9",
            "tmux_name": "acc-codex-9",
            "kind": "codex",
            "summary": "Fix live session error",
            "project_name": "agent_command_center",
            "observed_model": "gpt-6.3-astra",
            "launch_env": {"ACC_MODEL_NAME": "GPT-6.2 Sol"},
        },
        {
            "id": "s10",
            "tmux_name": "acc-codex-10",
            "kind": "codex",
            "summary": "Launched with Sol",
            "project_name": "agent_command_center",
            "launch_env": {"ACC_MODEL_NAME": "GPT-6.2 Sol"},
        },
    ]
    rows.append({"key": "2", "kind": "codex", "phase": "DONE", "tmux_name": "acc-codex-10"})
    payload = build_model_status_payload(rows, registry, now=NOW)
    agents = {agent["tmux_name"]: agent for provider in payload["providers"] for agent in provider["agents"]}
    assert agents["acc-codex-9"]["model"] == "GPT-6.3 Astra", agents["acc-codex-9"]["model"]
    assert agents["acc-codex-10"]["model"] == "GPT-6.2 Sol", agents["acc-codex-10"]["model"]
    print(None)


def test_antigravity_slug_row_shows_label_and_effort_badge():
    """Publish an effort-suffixed antigravity slug as the label plus reasoning effort.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"key": "1", "kind": "antigravity", "phase": "RUNNING", "tmux_name": "acc-aa-1", "active_turn": True}]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-aa-1",
            "kind": "antigravity",
            "summary": "Gemini session",
            "project_name": "agent_command_center",
            "observed_model": "gemini-4-neon-high",
            "launch_env": {},
        },
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agents = {agent["tmux_name"]: agent for provider in payload["providers"] for agent in provider["agents"]}
    assert agents["acc-aa-1"]["model"] == "Gemini 4 Neon", agents["acc-aa-1"]["model"]
    assert agents["acc-aa-1"]["reasoning_effort"] == "high", agents["acc-aa-1"]
    print(None)


def test_agent_row_falls_back_to_project_name_and_registry_path():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    codex_agent = payload["providers"][1]["agents"][0]
    assert codex_agent["title"] == "phrase_automation"
    assert codex_agent["worktree"] == ""
    assert codex_agent["session_id"] == "s3"


def test_done_row_publishes_stable_completion_time():
    """Pane activity after completion must not become a new completion id."""
    rows = _status_rows()
    finished = NOW - timedelta(minutes=5)
    rows[-1]["last_worked_at"] = finished.isoformat()
    rows[-1]["last_activity_at"] = NOW.isoformat()

    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    codex_agent = payload["providers"][1]["agents"][0]
    assert codex_agent["last_worked_at"] == finished.isoformat()


def test_agent_row_publishes_only_confirmed_ready_identity():
    """Work-history timestamps cannot manufacture an unread completion."""
    rows = _status_rows()
    rows[-1]["last_worked_at"] = NOW.isoformat()
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    assert payload["providers"][1]["agents"][0]["ready_completed_at"] == ""

    finished = NOW - timedelta(seconds=5)
    rows[-1]["ready_completed_at"] = finished
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    assert payload["providers"][1]["agents"][0]["ready_completed_at"] == finished.isoformat()


def test_codex_account_identity_is_published_only_for_codex():
    rows = _status_rows()
    rows[-1]["codex_instance"] = "3"
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW, codex_instance_count=3)

    assert payload["codex_instance_count"] == 3
    assert payload["providers"][1]["agents"][0]["codex_instance"] == 3
    assert payload["providers"][0]["agents"][0]["codex_instance"] is None


def test_codex_account_identity_uses_pinned_launch_env_when_status_lacks_it():
    registry = _registry_rows()
    registry[-1]["launch_env"] = {"ACC_CODEX_INSTANCE": "2"}
    payload = build_model_status_payload(_status_rows(), registry, now=NOW)

    assert payload["providers"][1]["agents"][0]["codex_instance"] == 2


def test_codex_account_count_reads_registry_without_seeding(tmp_path):
    registry = tmp_path / "codex-instances.json"
    assert registered_codex_instance_count(tmp_path) == 1
    assert not registry.exists()
    registry.write_text(json.dumps({"instances": [{"id": 1}, {"id": 2}, {"id": 3}]}))
    assert registered_codex_instance_count(tmp_path) == 3
    registry.write_text("broken")
    assert registered_codex_instance_count(tmp_path) == 1


def test_worktree_probe_overrides_registry_path():
    payload = build_model_status_payload(
        _status_rows(),
        _registry_rows(),
        now=NOW,
        worktree_for=lambda name: "/live/pane/cwd" if name == "acc-claude-1" else "",
    )

    assert payload["providers"][0]["agents"][0]["worktree"] == "/live/pane/cwd"


def test_entries_expose_as_dict_are_normalized():
    class Entry:
        def as_dict(self):
            return {"key": "9", "kind": "grok", "phase": "RUNNING", "tmux_name": "acc-grok-1"}

    payload = build_model_status_payload([Entry()], [], now=NOW)

    assert payload["providers"][0]["kind"] == "grok"
    assert payload["total_running"] == 1


def test_rows_without_kind_are_skipped():
    payload = build_model_status_payload([{"key": "x", "phase": "RUNNING"}], [], now=NOW)

    assert payload["providers"] == []
    assert payload["total_live"] == 0


def test_unknown_provider_gets_generic_icon():
    meta = provider_meta("brandnew")

    assert meta["icon"] == "acc-provider-generic-symbolic"
    assert meta["label"] == "Brandnew"


def test_antigravity_provider_uses_antigravity_symbolic_icon():
    """Verify Antigravity publishes its dedicated symbolic icon name.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    meta = provider_meta("antigravity")

    assert meta["icon"] == "acc-provider-antigravity-symbolic"
    assert meta["label"] == "Antigravity"
    print(None)


def test_git_branch_reads_worktree_pointer(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(repo)], check=True)

    assert git_branch(str(repo)) == "feat/x"
    assert git_branch(str(tmp_path / "missing")) == ""
    assert git_branch("") == ""


def test_provider_groups_keep_stable_order_and_valid_capacity_clocks():
    """Publish tied rows in input order and only retain valid paused clocks.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [
        {"key": key, "phase": phase, "kind": kind, "model_at_capacity": True,
         "paused_elapsed_seconds": elapsed, "loaded_skills": []}
        for key, phase, kind, elapsed in [
            ("a", "WAITING", "custom", -1),
            ("b", "RUNNING", "custom", True),
            ("c", "INTERRUPTED", "custom", 0),
            ("d", "DONE", "codex", 10),
        ]
    ]
    payload = build_model_status_payload(iter(rows), [], now=NOW, codex_instance_count=0)
    assert payload["codex_instance_count"] == 1
    assert payload["total_live"] == 4 and payload["total_running"] == 1
    codex, custom = payload["providers"]
    assert codex["kind"] == "codex" and codex["agents"][0]["paused_elapsed_seconds"] == 10
    assert custom["kind"] == "custom" and custom["attention"] == 2
    assert [(row["key"], row.get("paused_elapsed_seconds")) for row in custom["agents"]] == [
        ("b", None), ("a", None), ("c", 0),
    ]
    print(None)


def test_payload_propagates_active_subagents_without_changing_tile_running_counts():
    """Propagate positive active_subagents on running agent rows while keeping tile counts unchanged.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [
        {"key": "a", "phase": "RUNNING", "kind": "antigravity", "active_turn": True, "active_subagents": 2, "loaded_skills": []},
        {"key": "b", "phase": "DONE", "kind": "antigravity", "active_subagents": 3, "loaded_skills": []},
    ]
    payload = build_model_status_payload(rows, [], now=NOW)
    assert payload["total_running"] == 1
    provider = payload["providers"][0]
    assert provider["running"] == 1
    by_key = {agent["key"]: agent for agent in provider["agents"]}
    assert by_key["a"]["active_subagents"] == 2
    assert "active_subagents" not in by_key["b"]
    print(None)
