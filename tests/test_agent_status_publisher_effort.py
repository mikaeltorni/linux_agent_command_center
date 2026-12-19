"""test_agent_status_publisher checks: effort scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_publish_tick_refreshes_codex_reasoning_effort(tmp_path, monkeypatch):
    """Publish each live effort change while retaining the saved launch selector.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    name = "acc-codex-effort"
    launch = ['codex', '-c', 'model_reasoning_effort="high"']
    registry = [{"id": "effort", "kind": "codex", "tmux_name": name, "launch_command": launch}]
    activity = {}
    prompt = "› Ask Codex to do anything\n\n"
    status = "  GPT-6.2-Sol {} · Context 66% left · No changes\n  ? for shortcuts\n"
    cases = [
        (prompt + status.format("high"), "high"),
        (prompt + status.format("xhigh"), "xhigh"),
        (prompt + "  GPT-6.2-Sol medium Fast · +2 -1\n  ⚠ 4 warnings · f2 to view\n", "medium"),
        (prompt + "  GPT-6.2-Sol default\n  ? for shortcuts\n", "default"),
        (status.format("xhigh") + prompt, "high"),
        ("› Draft begins here\n  GPT-6.2-Sol xhigh · Context 66% left · No changes\n", "high"),
    ]
    for offset, (pane, expected) in enumerate(cases):
        snapshot = publish_agent_status_tick(
            {"agents": {}}, registry, now=_now() + timedelta(seconds=offset),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, apply_outlines=False, activity_state=activity,
            harness_rates=[],
        )
        status_row = snapshot["by_tmux"][name]
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        bar_row = bar["providers"][0]["agents"][0]
        assert status_row.get("reasoning_effort") == expected, pane
        assert bar_row.get("reasoning_effort") == expected, pane
    assert launch == ['codex', '-c', 'model_reasoning_effort="high"']
    print(None)


def test_publish_tick_publishes_vibe_reasoning_effort_from_session_journal(tmp_path, monkeypatch):
    """Publish the vibe session's live thinking level into snapshot and taskbar rows.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-effort" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    name = "acc-vibe-effort"
    registry = [{
        "id": "vibe-effort", "kind": "vibe", "tmux_name": name,
        "runtime_session_id": "vibe-effort",
        "launch_env": {"VIBE_HOME": str(vibe_home)},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }]
    pane = "⠋ working on the task\n"
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=_now(),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        state_dir=tmp_path, apply_outlines=False, activity_state={},
        harness_rates=[],
    )
    status_row = snapshot["by_tmux"][name]
    bar = json.loads((tmp_path / "model_status_bar.json").read_text())
    bar_row = bar["providers"][0]["agents"][0]
    assert status_row.get("reasoning_effort") == "high"
    assert bar_row.get("reasoning_effort") == "high"
    assert bar_row.get("model") == "Mistral Large 4"
    print(None)


def test_publish_tick_prefers_vibe_launch_env_thinking_over_journal(tmp_path, monkeypatch):
    """An explicit Vibe thinking override in the launch env wins over the journal value.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-env-effort" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    name = "acc-vibe-env-effort"
    registry = [{
        "id": "vibe-env-effort", "kind": "vibe", "tmux_name": name,
        "runtime_session_id": "vibe-env-effort",
        "launch_env": {"VIBE_HOME": str(vibe_home), "VIBE_MODELS__mistral-large-4-0__THINKING": "low"},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }]
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=_now(),
        capture_pane=lambda _: "idle\n", tmux_has_session=lambda _: True,
        state_dir=tmp_path, apply_outlines=False, activity_state={},
        harness_rates=[],
    )
    assert snapshot["by_tmux"][name].get("reasoning_effort") == "low"
    print(None)


@pytest.mark.parametrize(("kind", "model", "effort", "expected"), [
    ("codex", "GPT-6.2-Sol", "low", "low"),
    ("codex", "GPT-6.2-Sol", "default", "none"),
    ("qwen", "qwen3.8-27b", "medium", "medium"),
    ("openrouter", "stealth/ox-alpha", "high", "high"),
    ("nvidia", "deepseek-ai/deepseek-v4-pro", "low", "low"),
    ("api", "auto", "minimal", "minimal"),
])
def test_live_effort_survives_session_recovery(tmp_path, monkeypatch, kind, model, effort, expected):
    """Recover the last live setting after the footer and tmux pane disappear.

    Parameters: tmp_path - isolated state; monkeypatch - runtime overrides;
        kind - harness; model - rendered name; effort - last live label;
        expected - native config value on resume.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} model={model} effort={effort} expected={expected}")
    from tracker_sessions import list_sessions, record_session, restore_session
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    name = f"acc-{kind}-effort"
    account = tmp_path / "account-2"
    runtime_id = "019f43ba-b518-76e1-8e18-42818648729e"
    launch = [
        kind, "--config", 'model_reasoning_effort="xhigh"', "-c", 'feature.name="test"',
        '-c=model_reasoning_effort="medium"', "--", "initial prompt",
    ]
    record_session(
        kind=kind, project_path=str(tmp_path), project_name="repo", summary="Effort",
        tmux_name=name, session_id="effort", runtime_session_id=runtime_id,
        launch_env={"CODEX_HOME": str(account)}, launch_command=launch, root=tmp_path,
    )
    for pane, visible in [
        (f"› Ask Codex to do anything\n\n  {model} xhigh · Context 66% left\n", "xhigh"),
        (f"› Ask Codex to do anything\n\n  {model} {effort} · Context 66% left\n", effort),
        (f"  {model} ultra · Context 66% left\n\n› Ask Codex to do anything\n", effort),
        ("› Menu hides the status line\n", effort),
    ]:
        snapshot = publish_agent_status_tick(
            {"agents": {}}, list_sessions(root=tmp_path),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, apply_outlines=False, activity_state={}, harness_rates=[],
        )
        assert snapshot["by_tmux"][name]["reasoning_effort"] == visible, pane

    assert list_sessions(root=tmp_path)[0]["launch_command"] == launch
    create = MagicMock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    assert restore_session(
        "effort", root=tmp_path, boot_restore=True,
        runtime_id_validator=lambda entry, native_id: native_id == runtime_id,
    )
    inner = create.call_args.args[2]
    assert json.loads(inner[inner.index("--env-json") + 1])["CODEX_HOME"] == str(account)
    assert inner[-2:] == ["resume", runtime_id]
    assert 'feature.name="test"' in inner
    assert "initial prompt" not in inner
    assert [arg for arg in inner if "model_reasoning_effort=" in arg] == [
        f'model_reasoning_effort="{expected}"',
    ]
    print(None)


def test_restore_uses_newer_native_effort_before_next_pane_sample(tmp_path, monkeypatch):
    """Recover an exact native checkpoint written after the latest pane sample.

    Parameters: tmp_path - isolated tracker and Codex account roots;
        monkeypatch - runtime overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    account = tmp_path / "account-2"
    runtime_id = "019f43ba-b518-76e1-8e18-42818648729e"
    name = "acc-codex-native-effort"
    tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="repo", summary="Effort",
        tmux_name=name, session_id="effort", runtime_session_id=runtime_id,
        launch_env={"CODEX_HOME": str(account)},
        launch_command=["codex", "-c", 'model_reasoning_effort="xhigh"'], root=tmp_path,
    )
    now = _now()
    publish_agent_status_tick(
        {"agents": {}}, tracker_sessions.list_sessions(root=tmp_path), now=now,
        capture_pane=lambda _: "› Ask Codex to do anything\n\n  GPT-6.2-Sol low\n",
        tmux_has_session=lambda _: True, state_dir=tmp_path, apply_outlines=False,
        activity_state={}, harness_rates=[],
    )
    rollout = account / "sessions" / f"rollout-{runtime_id}.jsonl"
    rollout.parent.mkdir(parents=True)
    records = [
        {"type": "session_meta", "payload": {"id": runtime_id}},
        {
            "type": "event_msg", "timestamp": (now + timedelta(seconds=1)).isoformat(),
            "payload": {"type": "thread_settings_applied", "thread_id": runtime_id,
                        "thread_settings": {"reasoning_effort": "high"}},
        },
        {
            "type": "event_msg", "timestamp": (now + timedelta(seconds=2)).isoformat(),
            "payload": {"type": "thread_settings_applied", "thread_id": "foreign-thread",
                        "thread_settings": {"reasoning_effort": "ultra"}},
        },
    ]
    rollout.write_text("".join(json.dumps(row) + "\n" for row in records))
    create = MagicMock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    for delta, expected in [(1, "high"), (-1, "low")]:
        records[1]["timestamp"] = (now + timedelta(seconds=delta)).isoformat()
        rollout.write_text("".join(json.dumps(row) + "\n" for row in records))
        assert tracker_sessions.restore_session("effort", root=tmp_path)
        inner = create.call_args.args[2]
        assert [arg for arg in inner if "model_reasoning_effort=" in arg] == [
            f'model_reasoning_effort="{expected}"',
        ]
    print(None)
