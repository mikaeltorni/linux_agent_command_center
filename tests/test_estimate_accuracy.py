"""Public regressions for conservative whole-task forecasts and their audit trail."""

from datetime import timedelta
import sqlite3

import pytest

from agent_task_estimation import TaskTimeHistory
from test_adaptive_task_estimation import seed, observe
from test_task_time_estimation import NOW, progress


def test_variable_completed_tasks_use_conservative_independent_outcomes(tmp_path):
    """Use the upper quartile of independent outcomes rather than an optimistic median.

    Parameters: tmp_path - isolated timing storage.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task, duration in enumerate((240, 480, 720)):
        for second in range(0, duration + 1, 20):
            observe(history, f"variable-{task}", 4 if second == duration else 0,
                    second, working=second < duration)
    result = observe(TaskTimeHistory(tmp_path), "next", 0, 0)
    assert result["calibration_sample_count"] == 3
    assert result["remaining_seconds"] == 600  # independent outcomes: Q3(240,480,720)
    assert result["calibration_target"] == "upper quartile"
    assert result["lower_seconds"] <= 600 <= result["upper_seconds"]
    with sqlite3.connect(history.path) as db:
        forecast = db.execute("SELECT predicted_seconds,raw_seconds,total_steps FROM forecasts WHERE task_key LIKE 'history:next:%'").fetchone()
    assert forecast == (600, result["baseline_remaining_seconds"], 4)
    # Repeated timer frames cannot replace the original displayed prediction.
    observe(history, "next", 0, 20)
    with sqlite3.connect(history.path) as db:
        assert db.execute("SELECT predicted_seconds FROM forecasts WHERE task_key LIKE 'history:next:%'").fetchone()[0] == 600
    print(None)


def test_fast_late_work_cannot_shorten_early_implementation_estimates(tmp_path):
    """Keep quick ending outcomes separate from an early ten-action workflow.

    Parameters: tmp_path - isolated timing storage.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        # Late monitoring offers trustworthy future time, never a whole-task sample.
        for second in range(0, 61, 20):
            history.observe(f"late-{task}", progress(10 if second == 60 else 8, 10),
                            now=NOW + timedelta(seconds=second), working=second < 60,
                            project="/project", kind="codex", model="model", effort="high",
                            run_started_at=NOW - timedelta(hours=1))
    restored = TaskTimeHistory(tmp_path)
    early = restored.estimate(progress(2, 10), project="/project", kind="codex", model="model", effort="high")
    assert early["calibration_sample_count"] == 0
    assert early["remaining_seconds"] == 480
    late = restored.estimate(progress(8, 10), project="/project", kind="codex", model="model", effort="high")
    assert late["calibration_sample_count"] == 3
    assert late["remaining_seconds"] == 60
    print(None)


def test_forecast_schema_upgrade_preserves_existing_history(tmp_path):
    """Retain legacy observations without fabricating a displayed forecast.

    Parameters: tmp_path - isolated legacy timing database.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    observe(history, "legacy", 1, 0)
    with sqlite3.connect(history.path) as db:
        columns = {row[1] for row in db.execute('PRAGMA table_info(forecasts)')}
        for column in ('predicted_seconds', 'total_steps'):
            if column in columns:
                db.execute(f'ALTER TABLE forecasts DROP COLUMN {column}')
    result = observe(TaskTimeHistory(tmp_path), "upgraded", 2, 0)
    assert result["remaining_seconds"] == 120
    assert result["sample_count"] == 3
    with sqlite3.connect(history.path) as db:
        old = db.execute("SELECT predicted_seconds,total_steps FROM forecasts WHERE task_key LIKE 'history:legacy:%'").fetchone()
        assert old == (None, None)
    print(None)
