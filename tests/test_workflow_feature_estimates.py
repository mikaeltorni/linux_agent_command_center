"""Running feature forecasts through the public estimator, publisher and panel."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from test_adaptive_task_estimation import seed
from test_task_time_estimation import NOW
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section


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


def test_published_feature_estimate_renders_and_refreshes_beside_active_description(tmp_path, monkeypatch):
    """Use one local forecast for the exact plan and refresh the running row's suffix.

    Parameters: tmp_path - isolated plan/state; monkeypatch - offline frame inputs.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    plan = cycle_plan(tmp_path, stage='3.1')
    state = tmp_path / 'state'
    seed(TaskTimeHistory(state), project=str(tmp_path))
    row = {'id': 'session', 'tmux_name': 'acc-session', 'project_path': str(tmp_path),
           'kind': 'codex', 'launch_env': {'ACC_WORKFLOW_FILE': str(plan),
           'CODEX_AGENT_MODEL_NAME': 'model', 'CODEX_AGENT_REASONING_EFFORT': 'high'}}
    snapshot = {'entries': [{'tmux_name': 'acc-session', 'run_active': True, 'task_started_at': NOW.isoformat()}]}
    rows = ({'number': '3.2', 'status': 'pending', 'summary': 'Improve estimates'},
            {'number': '4.2', 'status': 'pending', 'summary': 'Display estimates'})
    monkeypatch.setattr(helper, 'read_workflow_code_summaries', lambda source: rows)
    monkeypatch.setattr(helper, 'read_plan_estimate', lambda source: snapshot['workflow_estimates'].get(str(source), {}))
    host = helper.OutlineFrameHost.__new__(helper.OutlineFrameHost)
    host.workflow = MagicMock(spec=None)
    host.workflow_project = ''
    host._workflow_checked_at = 0
    for seconds in (0, 20):
        attach_task_estimates(snapshot, [row], state_dir=state, now=NOW + timedelta(seconds=seconds))
    result = snapshot['entries'][0]['task_time_estimate']
    assert result['feature_estimates']['parser']['remaining_seconds'] == 160
    assert snapshot['workflow_estimates'][str(plan)] == result
    host.set_workflow_project(str(plan))
    spec = host.workflow.update_spec.call_args.args[0]
    plan_progress = read_workflow_progress(plan)
    assert spec.text().splitlines()[1:] == [
        '3 · Improve estimates · ~3m left',
        *expected_stage_section(plan_progress),
        '', 'Todo:', '4 · Display estimates']
    cycle_plan(tmp_path, stage='3.2')
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW + timedelta(seconds=40))
    host._refresh_workflow()
    refreshed = host.workflow.update_spec.call_args.args[0]
    assert refreshed.text().splitlines()[1] == '3 · Improve estimates · ~2m left'
    # Another session without forecasts cannot inherit this session's suffix.
    other = cycle_plan(tmp_path, name='other')
    host.set_workflow_project(str(other))
    assert host.workflow.update_spec.call_args.args[0].text().splitlines()[1] == '3 · Improve estimates'
    print(None)


@pytest.mark.parametrize('payload', [None, {}, {'parser': {'status': 'complete', 'label': '~8m left'}},
                                    {'parser': []}, {'parser': {'status': 'estimated', 'label': 123}}])
def test_missing_or_invalid_feature_forecasts_preserve_description(tmp_path, payload):
    """Keep unfinished descriptions readable without a trustworthy feature forecast.

    Parameters: tmp_path - independent plan; payload - absent, invalid or stale forecast.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} payload={payload}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage='3.1'))
    rows = ({'number': '3.2', 'status': 'pending', 'summary': 'Improve estimates'},)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows, feature_estimates=payload)
    assert spec.text().splitlines()[1] == '3 · Improve estimates'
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
