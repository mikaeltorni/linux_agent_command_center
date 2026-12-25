"""Public regressions for Antigravity task-time history and live forecasts."""

from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

import pytest

from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from test_task_time_estimation import NOW, progress, registry


def planner_response(seconds, model="gemini-4-neon-medium", **fields):
    """Build one native Antigravity PLANNER_RESPONSE transcript record.

    Parameters: seconds - offset from NOW; model - native model slug;
        fields - extra top-level record values.
    Returns: a transcript record mapping.
    """
    print(f"seconds={seconds} model={model} fields={fields}")
    result = {
        "type": "PLANNER_RESPONSE",
        "source": "MODEL",
        "status": "DONE",
        "created_at": (NOW + timedelta(seconds=seconds)).isoformat(),
        "model": model,
        **fields,
    }
    print(result)
    return result


def journal_entries(*events, launch="launch-1"):
    """Build sanitized Antigravity status journal rows from (offset, state) pairs.

    Parameters: events - sequence of (seconds_from_NOW, state) pairs; launch - launch token.
    Returns: list of journal row mappings.
    """
    print(f"events={events} launch={launch}")
    result = [
        {"at": (NOW + timedelta(seconds=offset)).timestamp(), "state": state, "launch": launch}
        for offset, state in events
    ]
    print(result)
    return result


def antigravity_row(tmp_path, name, records, journal=None, launch_command=None, launch_env=None):
    """Create a completed Antigravity plan with isolated transcript and optional journal.

    Parameters: tmp_path - isolated storage; name - session identity; records - transcript rows;
        journal - optional status journal rows; launch_command - optional argv list;
        launch_env - optional extra environment values.
    Returns: registry metadata for the Antigravity session.
    """
    print(f"tmp_path={tmp_path} name={name} records={len(records)} journal={None if journal is None else len(journal)} launch_command={launch_command} launch_env={launch_env}")
    row = registry(tmp_path, name)
    ag_home = tmp_path / "antigravity"
    transcript = ag_home / "brain" / name / ".system_generated" / "logs" / "transcript.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    if journal is not None:
        journal_path = tmp_path / "state" / "antigravity" / f"{name}.jsonl"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("\n".join(map(json.dumps, journal)), encoding="utf-8")
    row.update(
        kind="antigravity",
        runtime_session_id=name,
        tmux_name=f"acc-antigravity-{name}",
        launch_command=launch_command if launch_command is not None else ["antigravity-acc", "-i", "task"],
    )
    row["launch_env"]["ANTIGRAVITY_HOME"] = str(ag_home)
    if launch_env:
        row["launch_env"].update(launch_env)
    print(row)
    return row


def test_backfill_learns_completed_antigravity_turns(tmp_path):
    """Forecast from three finished Antigravity tasks using native transcripts and journals.

    Parameters: tmp_path - isolated plans, transcripts, journals and timing store.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    rows = [
        antigravity_row(
            tmp_path,
            f"done-{index}",
            [planner_response(60)],
            journal=journal_entries((0, "working"), (40, "reviewing"), (60, "working"), (140, "idle")),
        )
        for index in range(3)
    ]
    assert history.backfill(rows) == 3
    assert history.backfill(rows) == 0
    result = history.estimate(progress(), kind="antigravity", model="gemini-4-neon-medium", effort="medium")
    assert result["status"] == "estimated"
    assert result["sample_count"] == 3
    # Active spans are (0, 40) + (60, 140) = 120s over 2 completed actions -> 60s/action * 3 remaining = 180s.
    assert result["remaining_seconds"] == 180
    print(None)


@pytest.mark.parametrize("records,journal", [
    pytest.param([planner_response(60)], journal_entries((0, "working")), id="unfinished-turn"),
    pytest.param([planner_response(60)], None, id="missing-journal"),
    pytest.param(
        [planner_response(30, "gemini-4-neon-medium"), planner_response(60, "gemini-4-neon-high")],
        journal_entries((0, "working"), (120, "idle")),
        id="mixed-model-effort",
    ),
    pytest.param(
        [planner_response(7300)],
        journal_entries((7300, "working"), (7400, "idle")),
        id="after-plan-finished",
    ),
    pytest.param([], journal_entries((0, "working"), (120, "idle")), id="no-model-evidence"),
])
def test_backfill_rejects_unproven_antigravity_turns(tmp_path, records, journal):
    """Leave history empty when an Antigravity task cannot be timed or attributed.

    Parameters: tmp_path - isolated storage; records - transcript rows; journal - status rows or None.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} records={len(records)} journal={journal}")
    history = TaskTimeHistory(tmp_path / "state")
    row = antigravity_row(tmp_path, "rejected", records, journal=journal)
    assert history.backfill([row]) == 0
    result = history.estimate(progress(), kind="antigravity", model="gemini-4-neon-medium", effort="medium")
    assert (result["status"], result["sample_count"]) == ("learning", 0)
    print(None)


def test_backfill_repairs_legacy_antigravity_stage_samples(tmp_path):
    """Backfill effort on pre-split Antigravity stage samples so stage forecasts use them.

    Parameters: tmp_path - isolated timing store.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    history.estimate(progress(), kind="antigravity")  # creates the tables
    with closing(sqlite3.connect(history.path)) as db, db:
        for index in range(3):
            db.execute(
                "INSERT INTO stage_samples "
                "(task_key, action_index, owner, seconds, project, kind, model, effort, recorded_at, verified) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (f"legacy-{index}", 0, "Write code", 90.0, "/tmp/proj", "antigravity",
                 "gemini-4-neon-medium", "", NOW.timestamp() + index),
            )
    before = history.estimate(progress(), kind="antigravity", model="gemini-4-neon-medium", effort="medium")
    assert before["status"] == "learning"
    history.backfill([])
    after = history.estimate(progress(), kind="antigravity", model="gemini-4-neon-medium", effort="medium")
    assert after["status"] == "estimated"
    assert after["history_kind"] == "workflow stages"
    assert after["stage_sample_counts"].get("Write code") == 3
    print(None)


@pytest.mark.parametrize("records,launch_command,launch_env,expected", [
    pytest.param(
        [planner_response(10, "gemini-4-neon-medium")],
        ["antigravity-acc", "-i", "task"],
        {},
        ("estimated", "gemini-4-neon-medium", "medium"),
        id="bare-launch-resolved",
    ),
    pytest.param(
        [planner_response(10, "gemini-4-neon-medium")],
        ["antigravity-acc", "-i", "task"],
        {"ACC_MODEL_NAME": "Gemini 4 Neon"},
        ("estimated", "gemini-4-neon-medium", "medium"),
        id="display-label-overridden",
    ),
    pytest.param(
        [planner_response(10, "gemini-4-neon-medium"), planner_response(20, "gemini-4-neon-high")],
        ["antigravity-acc", "--model", "gemini-4-neon-medium", "-i", "task"],
        {},
        ("estimated", "gemini-4-neon-high", "high"),
        id="latest-switch-wins",
    ),
    pytest.param(
        [planner_response(10, "gemini-4-neon-medium"), {"type": "GENERIC", "content": "x" * 600_000}],
        ["antigravity-acc", "-i", "task"],
        {},
        ("estimated", "gemini-4-neon-medium", "medium"),
        id="reply-behind-large-output",
    ),
    pytest.param(
        [],
        ["antigravity-acc", "--model", "gemini-4-neon-high", "-i", "task"],
        {},
        ("estimated", "gemini-4-neon-high", "high"),
        id="no-reply-yet-uses-launch-flag",
    ),
])
def test_live_antigravity_forecast_uses_native_model(tmp_path, records, launch_command, launch_env, expected):
    """Match live Antigravity sessions to history stored under their native model and effort.

    Parameters: tmp_path - isolated state; records - live transcript;
        launch_command - launch argv; launch_env - extra launch environment;
        expected - (status, model, reasoning_effort).
    Returns: None.
    """
    print(f"tmp_path={tmp_path} records={len(records)} launch_command={launch_command} launch_env={launch_env} expected={expected}")
    state = tmp_path / "state"
    history = TaskTimeHistory(state)
    for index in range(3):
        history.record_completed(f"m-{index}", seconds=120, units=2, kind="antigravity",
                                 model="gemini-4-neon-medium", effort="medium")
        history.record_completed(f"h-{index}", seconds=180, units=2, kind="antigravity",
                                 model="gemini-4-neon-high", effort="high")
    row = antigravity_row(tmp_path, "live", records, launch_command=launch_command, launch_env=launch_env)
    Path(row["launch_env"]["ACC_WORKFLOW_FILE"]).write_text(
        "## Tasks\n| 1 | Write code | in_progress | now |\n## Microsteps\n"
        "| 1 | Write code | One | in_progress | - |\n| 2 | Write code | Two | pending | - |\n",
        encoding="utf-8",
    )
    snapshot = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True}]}
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW)
    result = snapshot["entries"][0]["task_time_estimate"]
    assert (result["status"], result["model"], result["reasoning_effort"]) == expected
    print(None)
