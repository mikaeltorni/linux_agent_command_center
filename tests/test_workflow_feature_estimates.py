"""Running feature forecasts through the public estimator, publisher and panel."""

from pathlib import Path

import pytest

from agent_task_estimation import TaskTimeHistory
from agent_workflow_status import read_workflow_progress
from test_adaptive_task_estimation import seed
from test_workflow_feature_cycle import cycle_plan


@pytest.mark.parametrize('stage,second,feature,remaining', [
    ('3.1', False, 'parser', 180), ('3.2', False, 'parser', 120),
    ('3.3', False, 'parser', 60), ('3.1', True, 'integration', 180),
    ('3.2', True, 'integration', 120),
])
def test_feature_estimate_stops_at_its_delivery_instead_of_whole_task(tmp_path, stage, second, feature, remaining):
    """Exclude future features and documentation from a current feature's remaining time.

    Parameters: tmp_path - independent history/plan; stage - active cycle stage;
        second - whether second feature runs; feature - required feature id;
        remaining - independent seconds needed for this cycle.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} stage={stage} second={second} feature={feature} remaining={remaining}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage=stage, second=second))
    history = TaskTimeHistory(tmp_path / 'state')
    seed(history)
    result = history.estimate(progress, project='/project', kind='codex', model='model', effort='high')
    feature_result = result['feature_estimates'][feature]
    assert feature_result['remaining_seconds'] == remaining
    assert feature_result['label'] == f'~{remaining // 60}m left'
    assert feature_result['remaining_seconds'] < result['remaining_seconds']
    assert set(result['feature_estimates']) == {feature}
    # Current elapsed time belongs only to the active action, not every future action.
    elapsed = history.estimate(progress, project='/project', kind='codex', model='model', effort='high',
                               current_step_seconds=20)
    assert elapsed['feature_estimates'][feature]['remaining_seconds'] == remaining - 20
    print(None)


def test_ended_skipped_and_learning_tasks_have_no_feature_forecast(tmp_path):
    """Hide feature predictions for tasks with no ongoing measured work.

    Parameters: tmp_path - isolated plan and history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    from dataclasses import replace
    plan = cycle_plan(tmp_path, stage='3.1')
    progress = read_workflow_progress(plan)
    history = TaskTimeHistory(tmp_path / 'state')
    assert history.estimate(progress)['feature_estimates'] == {}
    seed(history)
    for ended in ('Interrupted', 'Complete'):
        result = history.estimate(replace(progress, ended=ended), project='/project', kind='codex', model='model', effort='high')
        assert result['feature_estimates'] == {}
    plan.write_text(plan.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    assert history.estimate(read_workflow_progress(plan))['feature_estimates'] == {}
    skipped = replace(progress, tasks=tuple((phase, 'skipped' if phase == 'Write code' else status) for phase, status in progress.tasks))
    assert history.estimate(skipped, project='/project', kind='codex', model='model', effort='high')['feature_estimates'] == {}
    print(None)
