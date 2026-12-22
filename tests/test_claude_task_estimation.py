"""Public regressions for Claude task-time history and live forecasts."""

from datetime import timedelta
import json
from pathlib import Path

import pytest

from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from test_task_time_estimation import NOW, progress, registry


def assistant(seconds, model="claude-opus-5-6", effort="high", **fields):
    """Build one native Claude assistant record.

    Parameters: seconds - offset from NOW; model - native model id; effort - reasoning effort;
        fields - extra top-level record values.
    Returns: a transcript record.
    """
    print(f"seconds={seconds} model={model} effort={effort} fields={fields}")
    result = {"type": "assistant", "timestamp": (NOW + timedelta(seconds=seconds)).isoformat(),
              "effort": effort, "message": {"model": model, "content": []}, **fields}
    print(result)
    return result


def turn_end(seconds, duration):
    """Build one native Claude turn-duration record.

    Parameters: seconds - finish offset from NOW; duration - turn length in seconds.
    Returns: a transcript record.
    """
    print(f"seconds={seconds} duration={duration}")
    result = {"type": "system", "subtype": "turn_duration", "uuid": f"turn-{seconds}",
              "timestamp": (NOW + timedelta(seconds=seconds)).isoformat(), "durationMs": duration * 1000}
    print(result)
    return result


def claude_row(tmp_path, name, records):
    """Create a completed Claude plan with its isolated native transcript.

    Parameters: tmp_path - isolated storage; name - session identity; records - transcript rows.
    Returns: registry metadata launched with the ambiguous ``opus`` alias.
    """
    print(f"tmp_path={tmp_path} name={name} records={len(records)}")
    row = registry(tmp_path, name)
    home = tmp_path / "claude"
    path = home / "projects" / "project" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(map(json.dumps, records)))
    row.update(kind="claude", runtime_session_id=name, tmux_name=f"acc-claude-{name}",
               launch_command=["claude", "--model", "opus", "--effort", "high"])
    row["launch_env"]["CLAUDE_CONFIG_DIR"] = str(home)
    print(row)
    return row


def test_backfill_learns_completed_claude_turns(tmp_path):
    """Forecast from three finished Claude tasks under the model that really ran.

    Parameters: tmp_path - isolated plans, transcripts and history.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    rows = [claude_row(tmp_path, f"done-{index}", [assistant(60), turn_end(120, 120)]) for index in range(3)]
    assert history.backfill(rows) == 3
    assert history.backfill(rows) == 0
    result = history.estimate(progress(), kind="claude", model="claude-opus-5-6", effort="high")
    assert result["status"] == "estimated"
    assert result["sample_count"] == 3
    assert result["remaining_seconds"] == 180  # 120 seconds / 2 actions * 3 remaining
    print(None)


@pytest.mark.parametrize("records", [
    pytest.param([assistant(60)], id="unfinished-turn"),
    pytest.param([assistant(30), assistant(60, effort="low"), turn_end(120, 120)], id="mixed-effort"),
    pytest.param([assistant(30), assistant(60, model="claude-opus-5-5"), turn_end(120, 120)], id="mixed-model"),
    pytest.param([assistant(7300), turn_end(7400, 100)], id="after-plan-finished"),
    pytest.param([turn_end(120, 120)], id="no-model-evidence"),
])
def test_backfill_rejects_unproven_claude_turns(tmp_path, records):
    """Leave history empty when a Claude turn cannot be timed or attributed.

    Parameters: tmp_path - isolated storage; records - insufficient transcript evidence.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} records={records}")
    history = TaskTimeHistory(tmp_path / "state")
    assert history.backfill([claude_row(tmp_path, "rejected", records)]) == 0
    result = history.estimate(progress(), kind="claude", model="claude-opus-5-6", effort="high")
    assert (result["status"], result["sample_count"]) == ("learning", 0)
    print(None)


def test_backfill_ignores_subagent_and_synthetic_models(tmp_path):
    """Attribute the task to its main model despite helper and error records.

    Parameters: tmp_path - isolated storage.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    records = [assistant(20, model="claude-haiku-4-5", isSidechain=True), assistant(30, model="<synthetic>"),
               assistant(60), turn_end(120, 120)]
    assert history.backfill([claude_row(tmp_path, "helpers", records)]) == 1
    result = history.estimate(progress(), kind="claude", model="claude-opus-5-6", effort="high")
    assert result["sample_count"] == 1
    print(None)


def test_slow_monitor_ticks_still_measure_live_pace(tmp_path):
    """Show a live-pace forecast although a loaded monitor polls only every 55 seconds.

    Parameters: tmp_path - isolated timing history without completed tasks.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    for tick, done in enumerate((0, 0, 1)):
        result = history.observe("slow", progress(done), working=True, now=NOW + timedelta(seconds=55 * tick),
                                 kind="claude", model="claude-opus-5-6", effort="low", run_started_at=NOW)
    assert result["status"] == "estimated"
    assert result["history_kind"] == "live pace"
    assert result["observed_active_seconds"] == 110
    assert result["remaining_seconds"] == 330  # one action took 110 seconds; three remain
    print(None)


@pytest.mark.parametrize("records,expected", [
    pytest.param([assistant(10)], ("estimated", "claude-opus-5-6", "high"), id="alias-resolved"),
    pytest.param([assistant(10, model="claude-opus-5-5", effort="low"), assistant(20)],
                 ("estimated", "claude-opus-5-6", "high"), id="latest-switch-wins"),
    pytest.param([assistant(10), assistant(20, model="claude-haiku-4-5", isSidechain=True)],
                 ("estimated", "claude-opus-5-6", "high"), id="subagent-ignored"),
    pytest.param([assistant(10), {"type": "user", "output": "x" * 600_000}],
                 ("estimated", "claude-opus-5-6", "high"), id="reply-behind-large-output"),
    pytest.param([], ("learning", "opus", "medium"), id="no-reply-yet"),
])
def test_live_claude_forecast_uses_native_model(tmp_path, records, expected):
    """Match a session launched by alias to history stored under its native model.

    Parameters: tmp_path - isolated state; records - live transcript; expected - status, model, effort.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} records={records} expected={expected}")
    state = tmp_path / "state"
    history = TaskTimeHistory(state)
    for index in range(3):
        history.record_completed(str(index), seconds=120, units=2, kind="claude",
                                 model="claude-opus-5-6", effort="high")
    row = claude_row(tmp_path, "live", records)
    row["launch_command"] = ["claude", "--model", "opus", "--effort", "medium"]
    Path(row["launch_env"]["ACC_WORKFLOW_FILE"]).write_text(
        "## Tasks\n| 1 | Write code | in_progress | now |\n## Microsteps\n"
        "| 1 | Write code | One | in_progress | - |\n| 2 | Write code | Two | pending | - |\n")
    snapshot = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "reasoning_effort": "medium"}]}
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW)
    result = snapshot["entries"][0]["task_time_estimate"]
    assert (result["status"], result["model"], result["reasoning_effort"]) == expected
    print(None)
