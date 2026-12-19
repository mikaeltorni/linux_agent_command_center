"""test_acc_model_status_bar checks: vibe scenarios (split from tests/test_acc_model_status_bar.py)."""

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


@pytest.mark.parametrize("model", ["GPT 6 point 2 Sol", "GPT 6.2 Sol", "gpt-6.2-sol"])
def test_dock_payload_uses_dotted_model_version(model):
    """Render a model name with its visual version in the dock menu.

    Parameters: model - saved speech label, dotted label, or model ID.
    Returns: None.
    """
    print(f"model={model}")
    registry = _registry_rows()
    registry[-1]["launch_env"] = {"CODEX_AGENT_MODEL_NAME": model}
    payload = build_model_status_payload(_status_rows(), registry, now=NOW)
    codex = next(provider for provider in payload["providers"] if provider["kind"] == "codex")
    assert codex["agents"][0]["model"] == "GPT-6.2 Sol"
    print(None)


def test_vibe_agent_rows_publish_the_session_model(tmp_path):
    """Vibe instances publish their model like codex instances do.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    root = home / "logs" / "session" / "unified" / "vibe-1"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(
        json.dumps({"session_id": "vibe-1", "config": {"active_model": "mistral-large-4-0"}}),
        encoding="utf-8",
    )
    rows = [
        {"key": "9", "kind": "vibe", "phase": "RUNNING", "tmux_name": "acc-vibe-1", "active_turn": True},
        {"key": "10", "kind": "vibe", "phase": "DONE", "tmux_name": "acc-vibe-2"},
    ]
    registry = [
        {"id": "v1", "tmux_name": "acc-vibe-1", "kind": "vibe", "project_name": "agent_command_center",
         "project_path": "/tmp/does-not-exist", "runtime_session_id": "vibe-1",
         "launch_env": {"VIBE_HOME": str(home)}},
        {"id": "v2", "tmux_name": "acc-vibe-2", "kind": "vibe", "project_name": "notes",
         "project_path": "/tmp/does-not-exist",
         "launch_env": {"VIBE_ACTIVE_MODEL": "zai-glm-5-3-flash"}},
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    vibe_provider = next(p for p in payload["providers"] if p["kind"] == "vibe")
    models = {agent["tmux_name"]: agent["model"] for agent in vibe_provider["agents"]}
    assert models["acc-vibe-1"] == "Mistral Large 4"
    assert models["acc-vibe-2"] == "GLM-5.3 Flash"
    print(models)
    print(None)


def test_vibe_bar_row_publishes_session_reasoning_effort(tmp_path):
    """A vibe status row without a snapshot effort still shows the session's thinking level.

    Parameters: tmp_path - isolated tracker state with a fake Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    journal = home / "logs" / "session" / "unified" / "vibe-bar" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    owner = {
        "id": "vibe-bar",
        "kind": "vibe",
        "tmux_name": "acc-vibe-bar",
        "summary": "Agent count merge",
        "project_name": "agent_command_center",
        "runtime_session_id": "vibe-bar",
        "launch_env": {"VIBE_HOME": str(home)},
    }
    row = {
        "key": "vibe-bar",
        "kind": "vibe",
        "phase": "RUNNING",
        "tmux_name": "acc-vibe-bar",
        "active_turn": True,
        "run_active": True,
        "run_started_at": NOW.isoformat(),
    }
    payload = build_model_status_payload([row], [owner], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["model"] == "Mistral Large 4"
    assert agent["reasoning_effort"] == "high"
    print(None)


def test_vibe_bar_row_keeps_snapshot_effort_over_session(tmp_path):
    """A snapshot-published vibe effort is not overwritten by the transcript fallback.

    Parameters: tmp_path - isolated tracker state with a fake Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    journal = home / "logs" / "session" / "unified" / "vibe-snap" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    owner = {
        "id": "vibe-snap",
        "kind": "vibe",
        "tmux_name": "acc-vibe-snap",
        "runtime_session_id": "vibe-snap",
        "launch_env": {"VIBE_HOME": str(home)},
    }
    row = {
        "key": "vibe-snap",
        "kind": "vibe",
        "phase": "RUNNING",
        "tmux_name": "acc-vibe-snap",
        "active_turn": True,
        "reasoning_effort": "max",
    }
    payload = build_model_status_payload([row], [owner], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["reasoning_effort"] == "max"
    print(None)
