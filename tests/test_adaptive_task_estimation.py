"""Adaptive estimates through public history and publisher APIs, using fresh state."""

from datetime import timedelta

import pytest

from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from test_task_time_estimation import NOW, progress, registry


def seed(history, rate=60, model="model", effort="high", project="/project"):
    """Save an independent initial measured cohort.

    Parameters: history - public store; rate - seconds per action; model - selector;
        effort - reasoning selector; project - cohort project.
    Returns: None.
    """
    print(f"history={history} rate={rate} model={model} effort={effort} project={project}")
    for index in range(3):
        history.record_completed(f"seed/{model}/{effort}/{project}/{index}", seconds=rate * 4,
                                 units=4, project=project, kind="codex", model=model, effort=effort)
    print(None)


def observe(history, session, done, seconds, *, total=4, working=True, model="model", effort="high"):
    """Observe one isolated task tick using a deterministic clock.

    Parameters: history - public store; session - task id; done - finished actions;
        seconds - active timeline offset; total - action count; working - run flag;
        model - model selector; effort - reasoning selector.
    Returns: the published estimate.
    """
    print(f"history={history} session={session} done={done} seconds={seconds} total={total} working={working} model={model} effort={effort}")
    result = history.observe(session, progress(done, total), now=NOW + timedelta(seconds=seconds),
                             working=working, project="/project", kind="codex", model=model,
                             effort=effort, run_started_at=NOW)
    print(result)
    return result


def train_slow_tasks(history):
    """Complete three measured tasks taking twice the seed's time.

    Parameters: history - public store.
    Returns: None.
    """
    print(f"history={history}")
    for task in range(3):
        for second in range(0, 481, 20):
            observe(history, f"slow-{task}", 4 if second == 480 else 0, second,
                    working=second < 480)
    print(None)


def test_slow_completed_steps_raise_remaining_time(tmp_path):
    """Revise the forecast when two observed actions take six minutes.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    initial = observe(history, "task", 0, 0)
    assert initial["remaining_seconds"] == 240
    for second in range(20, 361, 20):
        result = observe(history, "task", 2 if second == 360 else 0, second)
    assert result["remaining_seconds"] == 240  # historical 60s vs measured 180s, two-action prior
    assert result["pace_multiplier"] == 2
    assert result["observed_active_seconds"] == 360
    assert result["remaining_steps"] == 2
    print(None)


def test_long_current_action_revises_instead_of_expiring(tmp_path):
    """Keep a qualified forecast when an action outlives all history.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    result = history.estimate(progress(3), project="/project", kind="codex", model="model",
                              effort="high", current_step_seconds=600)
    assert result["status"] == "estimated"
    assert result["remaining_seconds"] == 240  # (two 60s priors + a censored 600s action) / 3
    later = history.estimate(progress(3), project="/project", kind="codex", model="model",
                             effort="high", current_step_seconds=1200)
    assert later["remaining_seconds"] == 440
    assert later["remaining_seconds"] > result["remaining_seconds"]
    assert result["tail_exceeded"] is True
    assert result["confidence"] == "low"
    assert result["upper_seconds"] > result["remaining_seconds"]
    assert result["label"] == "~4m left"
    assert later["label"] == "~8m left"
    print(None)


def test_empirical_survivors_supply_long_action_residual(tmp_path):
    """Condition a running action on measured durations that exceed its elapsed time.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    for index, rate in enumerate((30, 40, 50, 60, 120, 180, 240)):
        history.record_completed(str(index), seconds=rate * 4, units=4, model="model", effort="high", kind="codex")
    result = history.estimate(progress(3), kind="codex", model="model", effort="high", current_step_seconds=100)
    assert result["remaining_seconds"] == 80  # median of surviving residuals 20,80,140
    assert result["tail_exceeded"] is False
    print(None)


def test_completed_forecast_errors_calibrate_future_tasks_without_double_counting(tmp_path):
    """Learn repeat underestimation with one vote per finished task and unit-drift correction.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_slow_tasks(history)
    restored = TaskTimeHistory(tmp_path)
    result = observe(restored, "next", 0, 0)
    assert result["sample_count"] == 6
    assert result["calibration_sample_count"] == 3
    assert result["baseline_remaining_seconds"] == 360  # cohort median is now 90s/action
    assert result["remaining_seconds"] == 480  # learned 120s/action, not 90s * 2
    assert result["calibration_multiplier"] == pytest.approx(4 / 3)
    assert abs(result["remaining_seconds"] - 480) < abs(result["baseline_remaining_seconds"] - 480)
    for second in range(1, 20):
        updated = observe(restored, "next", 0, second)
        assert updated["calibration_sample_count"] == 3
    assert not (tmp_path / "notes.json").exists()
    print(None)


def test_forecasts_from_missed_intervals_do_not_calibrate(tmp_path):
    """Disqualify prediction outcomes after an unobserved active gap.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        observe(history, f"gap-{task}", 0, 0)
        observe(history, f"gap-{task}", 4, 480, working=False)
    result = observe(history, "next", 0, 0)
    assert result["sample_count"] == 3
    assert result["calibration_sample_count"] == 0
    assert result["remaining_seconds"] == 240
    print(None)


def test_forecast_calibration_is_model_effort_specific(tmp_path):
    """Prevent faster or foreign selectors from inheriting slow-run correction.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    seed(history, effort="low")
    seed(history, model="other")
    train_slow_tasks(history)
    for model, effort in (("model", "low"), ("other", "high")):
        result = observe(history, f"next-{model}-{effort}", 0, 0, model=model, effort=effort)
        assert result["remaining_seconds"] == 240
        assert result["calibration_sample_count"] == 0
    print(None)


def test_pauses_freeze_pace_and_remaining_prediction(tmp_path):
    """Exclude known idle time from adaptive estimates and completed outcomes.

    Parameters: tmp_path - fresh local state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    observe(history, "task", 0, 0)
    before = observe(history, "task", 0, 20, working=False)
    after = observe(TaskTimeHistory(tmp_path), "task", 0, 3600, working=False)
    assert after["observed_active_seconds"] == before["observed_active_seconds"] == 20
    assert after["remaining_seconds"] == before["remaining_seconds"] == 220
    print(None)


def test_publisher_updates_all_consumers_after_progress_changes(tmp_path):
    """Publish revised pace through the shared timer metadata and plan-path lookup.

    Parameters: tmp_path - temporary state and plan.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = registry(tmp_path)
    row["launch_command"] = ["codex", "-m", "model", "--effort", "high"]
    state = tmp_path / "state"
    seed(TaskTimeHistory(state), project=row["project_path"])
    from pathlib import Path
    plan_path = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
    snapshot = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat()}]}
    for second in range(0, 361, 20):
        done = 2 if second == 360 else 0
        plan_path.write_text("## Tasks\n| 1 | Write code | in_progress | |\n## Microsteps\n" +
                            "".join(f"| {i} | Write code | Action {i} | {'complete' if i <= done else 'pending'} | |\n" for i in range(1, 5)))
        attach_task_estimates(snapshot, [row], state_dir=state, now=NOW + timedelta(seconds=second))
    result = snapshot["entries"][0]["task_time_estimate"]
    assert result["remaining_seconds"] == 240
    assert result["pace_multiplier"] == 2
    assert snapshot["workflow_estimates"][str(plan_path)] == result
    print(None)


def test_late_monitor_uses_newly_observed_steps_without_training_incomplete_history(tmp_path):
    """Adjust live pace from a known suffix while rejecting unknown prior timing.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for second in range(0, 121, 20):
        result = history.observe("late", progress(3 if second == 120 else 2),
                                 working=True, now=NOW + timedelta(seconds=second),
                                 project="/project", kind="codex", model="model", effort="high",
                                 run_started_at=NOW - timedelta(hours=1))
    assert result["remaining_seconds"] == 80  # two 60s priors and one known 120s action
    assert result["pace_sample_steps"] == 1
    assert result["sample_count"] == 3
    assert result["calibration_sample_count"] == 0
    observe(history, "late", 4, 140, working=False)
    unchanged = observe(history, "next", 0, 0)
    assert unchanged["sample_count"] == 3
    assert unchanged["remaining_seconds"] == 240
    print(None)


@pytest.mark.parametrize("change,remaining,votes", [("effort", 240, 0), ("scope", 60, 3), ("late_start", 80, 3)])
def test_only_known_remaining_intervals_train_forecast_bias(tmp_path, change, remaining, votes):
    """Learn only known future time after invalidating unknown earlier evidence.

    Parameters: tmp_path - fresh local store; change - observation transition;
        remaining - independently measured remaining-time expectation;
        votes - trustworthy forecast outcome count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} change={change} remaining={remaining} votes={votes}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        session = f"{change}-{task}"
        for second in range(0, 81, 20):
            plan = progress(4 if second == 80 else 0)
            if change == "scope" and second > 0:
                from dataclasses import replace
                plan = replace(plan, microsteps=tuple(replace(step, action="Revised " + step.action) for step in plan.microsteps))
            history.observe(session, plan, working=second < 80, now=NOW + timedelta(seconds=second),
                            project="/project", kind="codex", model="model",
                            effort="low" if change == "effort" and second > 0 else "high",
                            run_started_at=NOW - timedelta(hours=1) if change == "late_start" else NOW)
        current = history.estimate(progress(0), project="/project", kind="codex", model="model", effort="high")
        assert current["sample_count"] == 3  # unknown prefix cannot train a whole-task sample
        assert current["calibration_sample_count"] == (task + 1 if votes else 0)
        assert current["remaining_seconds"] == (remaining if task == 2 else 240)
    print(None)


def test_many_progress_updates_still_give_one_calibration_vote_per_task(tmp_path):
    """Require three independent tasks rather than several rows from one task.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(2):
        for done in range(7):
            observe(history, f"many-{task}", done, done * 20, total=6, working=done < 6)
    result = history.estimate(progress(2, 6), project="/project", kind="codex", model="model", effort="high")
    assert result["calibration_sample_count"] == 2
    assert result["calibration_multiplier"] == 1
    assert result["remaining_seconds"] == 240
    print(None)


def test_early_calibration_does_not_supply_unmeasured_final_action_bias(tmp_path):
    """Keep progress-stage calibration separate when no final-action outcome exists.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_slow_tasks(history)
    result = history.estimate(progress(3), project="/project", kind="codex", model="model", effort="high")
    assert result["calibration_sample_count"] == 0
    assert result["calibration_multiplier"] == 1
    assert result["remaining_seconds"] == 90
    print(None)


def test_whole_task_forecast_bias_does_not_mix_with_microstep_calibration(tmp_path):
    """Separate empirical error units when structured history becomes sufficient.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    for index in range(3):
        history.record_completed(f"legacy-{index}", seconds=240, units=1, per_task=True,
                                 project="/project", kind="codex", model="model", effort="high")
    before = observe(history, "initial", 0, 0)
    assert before["history_kind"] == "task totals"
    train_slow_tasks(history)
    result = observe(history, "next", 0, 0)
    assert result["history_kind"] == "microsteps"
    assert result["remaining_seconds"] == 480
    assert result["calibration_sample_count"] == 0
    assert result["calibration_multiplier"] == 1
    print(None)


def test_remaining_time_after_an_active_gap_can_learn_only_the_new_suffix(tmp_path):
    """Discard missed-time forecasts and learn a fresh, completely observed suffix.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        observe(history, f"resume-{task}", 0, 0)
        # The 600-second active gap must invalidate the initial 240-second forecast.
        for second in range(600, 661, 20):
            observe(history, f"resume-{task}", 4 if second == 660 else 0, second, working=second < 660)
        current = history.estimate(progress(0), project="/project", kind="codex", model="model", effort="high")
        assert current["sample_count"] == 3
        assert current["calibration_sample_count"] == task + 1
    assert current["remaining_seconds"] == 60  # only 60 known seconds remain after the gap
    assert current["calibration_multiplier"] == pytest.approx(0.25)
    print(None)
