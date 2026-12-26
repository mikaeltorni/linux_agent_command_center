"""Public checks for the read-only task-estimate accuracy evaluator."""

from __future__ import annotations

import gc
import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing

import pytest

from agent_task_estimation import TaskTimeHistory
from rust_tools import tool_path


def evaluate(state_dir, *arguments):
    """Run the evaluator on one state directory.

    Parameters: state_dir - directory with the history; arguments - further options.
    Returns: the completed process, which must have succeeded.
    """
    print(f"state_dir={state_dir} arguments={arguments}")
    command = [tool_path("acc-estimate-accuracy"), "--state-dir", str(state_dir), *arguments]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    print(result)
    return result


def report(state_dir):
    """Read the JSON evaluation of one state directory.

    Parameters: state_dir - directory with the history.
    Returns: the decoded report.
    """
    print(f"state_dir={state_dir}")
    result = json.loads(evaluate(state_dir, "--json").stdout)
    print(result)
    return result


def seed_forecasts(tmp_path, rows):
    """Create the history schema and insert explicit forecast outcome rows.

    Parameters: tmp_path - isolated state directory; rows - tuples of the 15 forecast columns.
    Returns: the history database path.
    """
    print(f"tmp_path={tmp_path} rows={rows}")
    history = TaskTimeHistory(tmp_path)
    history.record_completed("schema-seed", seconds=60, units=1)
    with closing(sqlite3.connect(history.path)) as db, db:
        db.executemany(
            "INSERT INTO forecasts (task_key, done, bucket, project, kind, model, effort, active, "
            "raw_seconds, unit_rate, actual_seconds, recorded_at, history_kind, predicted_seconds, total_steps) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
    path = history.path
    # A connection that is closed later would rewrite the file during the test.
    del history
    gc.collect()
    print(path)
    return path


def forecast(task_key, done, predicted, actual, *, bucket="middle", history_kind="workflow stages"):
    """Build one forecast outcome row with explicit timing values.

    Parameters: task_key - task identity; done - completed action count; predicted - displayed seconds;
        actual - measured remaining seconds; bucket - progress bucket; history_kind - forecast model family.
    Returns: the 15-column forecast tuple.
    """
    print(f"task_key={task_key} done={done} predicted={predicted} actual={actual} bucket={bucket} history_kind={history_kind}")
    result = (task_key, done, bucket, "/project", "codex", "model", "high", 0.0,
              1000.0, 100.0, actual, 1.0, history_kind, predicted, 4)
    print(result)
    return result


def seed_stages(tmp_path, rows):
    """Create the history schema and insert verified stage action durations.

    Parameters: tmp_path - isolated state directory; rows - tuples of (task_key, action_index, owner, seconds).
    Returns: the history database path.
    """
    print(f"tmp_path={tmp_path} rows={rows}")
    history = TaskTimeHistory(tmp_path)
    history.record_completed("schema-seed", seconds=60, units=1)
    with sqlite3.connect(history.path) as db:
        db.executemany(
            "INSERT INTO stage_samples (task_key, action_index, owner, seconds, project, kind, model, "
            "effort, recorded_at, verified) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(task, index, owner, seconds, "/project", "codex", "model", "high", 1.0, 1)
             for task, index, owner, seconds in rows],
        )
    print(history.path)
    return history.path


def test_summary_reports_prediction_error_bias_and_first_forecast(tmp_path):
    """Compare each displayed forecast with measured remaining active work and keep first forecasts separate.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = seed_forecasts(tmp_path, [
        forecast("task-a", 0, 100, 50),
        forecast("task-a", 1, 40, 20),
        forecast("task-b", 0, 100, 800),
        forecast("task-b", 1, 10, 0),
        forecast("task-c", 0, 0, 60),
    ])
    summary = report(tmp_path)["forecasts"]
    assert summary["rows"] == 5
    assert summary["usable_rows"] == 3
    assert summary["zero_actual_rows"] == 1
    assert summary["zero_prediction_rows"] == 1
    assert summary["tasks"] == 2
    overall = summary["overall"]
    assert overall["points"] == 3
    assert overall["median_predicted_actual_ratio"] == pytest.approx(2.0)
    assert overall["median_relative_error"] == pytest.approx(1.0)
    assert overall["median_absolute_error_seconds"] == pytest.approx(50.0)
    assert overall["overestimated_share"] == pytest.approx(2 / 3)
    assert overall["within_two_minutes_share"] == pytest.approx(2 / 3)
    assert overall["within_five_minutes_share"] == pytest.approx(2 / 3)
    first = summary["first_forecast"]
    assert first["points"] == 2
    assert first["median_predicted_actual_ratio"] == pytest.approx(1.0625)  # median(2.0, 0.125)
    assert first["median_relative_error"] == pytest.approx(0.9375)  # median(1.0, 0.875)
    assert first["median_absolute_error_seconds"] == pytest.approx(375.0)  # median(50, 700)
    assert first["overestimated_share"] == pytest.approx(0.5)
    assert first["within_two_minutes_share"] == pytest.approx(0.5)
    assert first["within_five_minutes_share"] == pytest.approx(0.5)
    print(None)


def test_summary_groups_outcomes_by_history_kind_and_bucket(tmp_path):
    """Keep whole-task models and progress buckets as separate accuracy cohorts.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = seed_forecasts(tmp_path, [
        forecast("stage-a", 0, 120, 60, bucket="first third", history_kind="workflow stages"),
        forecast("stage-b", 0, 120, 60, bucket="first third", history_kind="workflow stages"),
        forecast("micro-a", 0, 90, 30, bucket="last", history_kind="microsteps"),
        forecast("legacy-a", 0, 90, 30, bucket="", history_kind=""),
    ])
    summary = report(tmp_path)["forecasts"]
    stages = summary["by_history_kind"]["workflow stages"]
    assert stages["points"] == 2
    assert stages["median_predicted_actual_ratio"] == pytest.approx(2.0)
    assert summary["by_history_kind"]["microsteps"]["points"] == 1
    assert summary["by_history_kind"]["microsteps"]["median_relative_error"] == pytest.approx(2.0)
    assert summary["by_history_kind"]["unknown"]["points"] == 1
    assert summary["by_bucket"]["first third"]["points"] == 2
    assert summary["by_bucket"]["last"]["median_relative_error"] == pytest.approx(2.0)
    assert summary["by_bucket"]["unknown"]["points"] == 1
    print(None)


def test_stage_replay_compares_upper_quartile_and_typical_targets(tmp_path):
    """Replay verified stage costs with leave-one-out profiles for both summary statistics.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = seed_stages(tmp_path, [
        ("t1", 0, "Write code/3.1", 10), ("t1", 1, "Write code/3.2", 100),
        ("t2", 0, "Write code/3.1", 20), ("t2", 1, "Write code/3.2", 200),
        ("t3", 0, "Write code/3.1", 30), ("t3", 1, "Write code/3.2", 300),
        ("t4", 0, "Write code/3.1", 40), ("t4", 1, "Write code/3.2", 400),
    ])
    replay = report(tmp_path)["stage_replay"]
    assert replay["tasks"] == 4
    assert replay["progress_points"] == 8
    typical = replay["typical_median"]
    # Leave-one-out medians: t1 330/110, t2 330/220, t3 220/330, t4 220/440.
    assert typical["points"] == 8
    assert typical["median_predicted_actual_ratio"] == pytest.approx(13 / 12)
    assert typical["median_relative_error"] == pytest.approx(0.5)
    quartile = replay["upper_quartile"]
    assert quartile["points"] == 8
    assert quartile["median_predicted_actual_ratio"] > typical["median_predicted_actual_ratio"]
    assert quartile["median_relative_error"] > typical["median_relative_error"]
    print(None)


def test_replay_falls_back_to_typical_stage_cost_for_sparse_owners(tmp_path):
    """Use a measured fallback when an owner lacks three independent completed tasks.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = seed_stages(tmp_path, [
        ("t1", 0, "Write code/3.1", 10), ("t2", 0, "Write code/3.1", 20),
        ("t1", 1, "Write documentation", 100),
    ])
    replay = report(tmp_path)["stage_replay"]
    # Owner before last task: 3.1 has two tasks so fallback median(10,20,100)=20;
    # documentation has one task so its own leave-one-out fallback stays 20 too.
    assert replay["tasks"] == 2
    assert replay["typical_median"]["points"] == 3
    assert replay["typical_median"]["median_predicted_actual_ratio"] > 0
    print(None)


def test_cli_writes_json_only_to_stdout_and_never_touches_history(tmp_path):
    """Keep the machine-readable report clean and open the history read-only.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = seed_forecasts(tmp_path, [forecast("task-a", 0, 100, 50)])
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    captured = evaluate(tmp_path, "--json")
    payload = json.loads(captured.stdout)
    assert payload["state_dir"] == str(tmp_path)
    assert payload["forecasts"]["usable_rows"] == 1
    assert payload["forecasts"]["overall"]["median_relative_error"] == pytest.approx(1.0)
    assert payload["stage_replay"]["tasks"] == 0
    assert "tests" not in captured.stdout and "parameters=" not in captured.stdout
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    print(None)


def test_empty_or_missing_state_reports_no_observations(tmp_path):
    """Report an empty evaluation without creating a database at a missing path.

    Parameters: tmp_path - isolated directory without history.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    absent = tmp_path / "absent"
    captured = evaluate(absent, "--json")
    payload = json.loads(captured.stdout)
    assert payload["forecasts"]["rows"] == 0
    assert payload["forecasts"]["tasks"] == 0
    assert payload["stage_replay"]["tasks"] == 0
    assert not absent.exists()
    print(None)


def test_text_report_lists_each_group(tmp_path):
    """Print the readable report, with groups in name order.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    seed_forecasts(tmp_path, [forecast("a", 0, 90, 60, bucket="last"), forecast("b", 0, 60, 60, bucket="first")])
    lines = evaluate(tmp_path).stdout.splitlines()
    assert lines[0] == f"Task estimate accuracy for {tmp_path}"
    assert lines[1] == "forecast rows=2 usable=2 tasks=2 zero actual=0 zero prediction=0"
    assert lines[2] == ("all forecasts: n=2 median predicted/actual=1.25 median relative error=25% "
                        "median abs error=0.2m overestimated=50% within 2m=100% within 5m=100%")
    assert [line.split(":")[0] for line in lines[4:7]] == ["model workflow stages", "bucket first", "bucket last"]
    assert lines[-2] == "typical median targets: no completed forecasts"
    print(None)


@pytest.mark.parametrize("arguments", [["--unknown"], ["--state-dir"], ["extra"]])
def test_wrong_arguments_exit_2(arguments):
    """Reject arguments the program does not know.

    Parameters: arguments - invalid command line.
    Returns: None.
    """
    print(f"arguments={arguments}")
    result = subprocess.run([tool_path("acc-estimate-accuracy"), *arguments], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (2, "")
    assert "usage: acc-estimate-accuracy" in result.stderr
    print(None)
