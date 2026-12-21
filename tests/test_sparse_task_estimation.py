"""Public timing regressions for workflows without whole-task calibration."""

import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from acc_afk_format import session_progress
from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from test_stage_task_estimation import predict, train_stages
from test_task_time_estimation import NOW, progress, registry


def vibe_task(tmp_path, name, fault=None):
    """Build an owned two-action plan and its native Vibe timing evidence.

    Parameters: tmp_path - isolated project root; name - registry identity; fault - invalid evidence variant.
    Returns: the session metadata for the publisher.
    """
    print(f"tmp_path={tmp_path} name={name} fault={fault}")
    row = registry(tmp_path, name)
    session = str(uuid4())
    row.update(kind="vibe", tmux_name=f"acc-vibe-{name}", runtime_session_id=session)
    env = row["launch_env"]
    env.pop("ACC_MODEL_NAME")
    env["VIBE_HOME"] = str(tmp_path / "vibe")
    plan = Path(env["ACC_WORKFLOW_FILE"])
    stamp = int(NOW.timestamp() * 1000)
    plan.with_suffix(".request.json").write_text(json.dumps({
        "requested_at_ns": stamp * 10**6, "turn_id": "missing" if fault == "turn" else "current",
    }))
    os.utime(plan, (stamp / 1000 + 180,) * 2)
    root = tmp_path / "vibe/logs/session/unified" / session
    generation = root / "generations/0001"
    generation.mkdir(parents=True)
    (root / "CURRENT").write_text(json.dumps({
        "generation": "0001", "session_id": "other" if fault == "pointer" else session,
    }))
    (root / "meta.json").write_text(json.dumps({"config": {"active_model": "mistral-large-4-0"}}))
    turn = {"startedAt": stamp - 10000, "completedAt": stamp + 200000,
            "termination": {"outcome": "interrupted" if fault == "interrupted" else "completed"}}
    api = {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}},
           "turn_outcomes": {"current": turn, "old": {**turn, "completedAt": stamp - 1000}}}
    doc = {"session_id": "other" if fault == "session" else session, "session_api": api,
           "snapshot": {"session": {"parentSessionId": "parent" if fault == "child" else None},
                        "latestTurn": {"id": "other" if fault == "later" else "current"}}}
    (generation / "projection-state.json").write_text("{" if fault == "malformed" else json.dumps(doc))
    (root / "journal").mkdir()
    events = [
        {"type": "callback_registered", "payload": {"kind": "user_input", "callback_id": "wait",
            "routing": {"turnId": "current", "createdAt": stamp + 30000}}},
        {"type": "callback_resolved", "payload": {"callback_id": "wait"}},
        {"type": "core_input", "payload": {"input": {"determinism": {"time_unix_ms": stamp + 90000}}}},
    ]
    (root / "journal/1.jsonl").write_text("\n".join(map(json.dumps, events)))
    print("result=<private session>")
    return row


def test_vibe_completed_turns_reach_running_afk_cards(tmp_path):
    """Recover matching Mistral High history and show estimates from investigation through coding.

    Parameters: tmp_path - isolated tracker and Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    rows = [vibe_task(tmp_path, f"finished-{index}") for index in range(3)]
    assert history.backfill(rows) == 3
    assert history.backfill(rows) == 0
    # 180 seconds between request and plan save minus a 60-second wait, over two actions.
    for done in (0, 2, 3):
        row = vibe_task(tmp_path, f"running-{done}")
        if done == 2:
            row["launch_env"]["VIBE_ACTIVE_MODEL"] = "mistral-large-4-0-3"
        path = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
        phases = ("Investigate", "Plan", "Establish worktree", "Write code", "Write documentation")
        states = ["complete" if i < done else "in_progress" if i == done else "pending" for i in range(5)]
        path.write_text("## Tasks\n" + "".join(
            f"| {i} | {phase} | {state} | |\n" for i, (phase, state) in enumerate(zip(phases, states), 1)
        ) + "## Microsteps\n" + "".join(
            f"| {i} | {phase} | - | - | Action {i} | {state} | |\n"
            for i, (phase, state) in enumerate(zip(phases, states), 1)))
        entry = {"tmux_name": row["tmux_name"], "phase": "RUNNING", "run_active": True,
                 "reasoning_effort": "high", "task_started_at": (NOW - timedelta(hours=1)).isoformat()}
        snapshot = {"entries": [entry]}
        attach_task_estimates(snapshot, [row], state_dir=tmp_path, now=NOW)
        estimate = snapshot["workflow_estimates"][str(path)]
        assert estimate["model"] == "mistral-large-4-0" and estimate["reasoning_effort"] == "high", done
        assert estimate["remaining_seconds"] == (5 - done) * 60, done
        assert session_progress(entry)[2] == f"~{5 - done}m left", done
        entry["reasoning_effort"] = "low"
        attach_task_estimates(snapshot, [row], state_dir=tmp_path, now=NOW)
        assert entry["task_time_estimate"]["status"] == "learning", done
    print(None)


@pytest.mark.parametrize("fault", ["turn", "session", "pointer", "later", "child", "interrupted", "malformed"])
def test_unconfirmed_vibe_history_stays_out_of_forecasts(tmp_path, fault):
    """Reject foreign, incomplete or unreadable turn evidence without training the cohort.

    Parameters: tmp_path - isolated timing state; fault - broken evidence variant.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} fault={fault}")
    history = TaskTimeHistory(tmp_path)
    assert history.backfill([vibe_task(tmp_path, "invalid", fault)]) == 0
    assert history.estimate(progress(), kind="vibe", model="mistral-large-4-0", effort="high")["sample_count"] == 0
    print(None)


def test_verified_stages_can_forecast_without_whole_task_samples(tmp_path):
    """Use independently measured suffixes even though no task start was observed.

    Parameters: tmp_path - isolated history.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    train_stages(history, late=True)
    estimate = predict(TaskTimeHistory(tmp_path), 2)
    assert estimate["remaining_seconds"] == 90  # delivery 60 + docs 30
    assert estimate["history_kind"] == "workflow stages"
    assert estimate["sample_count"] == 0
    assert estimate["stage_sample_counts"] == {"Write code/3.3": 3, "Write documentation": 3}
    assert estimate["feature_estimates"]["F1"]["remaining_seconds"] == 60
    print(None)


def test_cold_start_uses_current_active_pace_and_freezes_at_pause(tmp_path):
    """Measure live work without training a historical cohort from an unfinished task.

    Parameters: tmp_path - isolated timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    for seconds, done, working, expected in (
        (0, 0, True, None), (20, 1, True, 60), (30, 1, False, 50),
        (3630, 1, True, 50), (3640, 2, True, 40), (3800, 2, True, None),
    ):
        result = history.observe("new", progress(done), now=NOW + timedelta(seconds=seconds),
                                 working=working, run_started_at=NOW, kind="opencode", model="flash")
        assert result["remaining_seconds"] == expected, seconds
        if expected is not None:
            assert result["history_kind"] == "live pace"
        assert result["confidence"] == "low" and result["sample_count"] == 0, seconds
    assert history.estimate(progress(), kind="opencode", model="flash")["status"] == "learning"
    print(None)
