"""Public checks for trustworthy stage costs and weighted remaining work."""

from dataclasses import replace
from datetime import timedelta

import pytest

from agent_task_estimation import TaskTimeHistory
from agent_workflow_status import WorkflowProgress, WorkflowMicrostep
from test_task_time_estimation import NOW
from test_adaptive_task_estimation import seed


def stage_plan(done=0, features=1):
    """Describe independent feature cycles followed by final documentation.

    Parameters: done - completed actions; features - feature cycle count.
    Returns: measured plan with stable test, implementation, delivery and documentation owners.
    """
    print(f'done={done} features={features}')
    steps = []
    for feature in range(features):
        for stage, action in (('3.1', 'Verify public behavior'), ('3.2', 'Implement capability'), ('3.3', 'Commit and deliver')):
            number = len(steps) + 1
            steps.append(WorkflowMicrostep(number, 'Write code', action,
                         'complete' if number <= done else 'in_progress' if number == done + 1 else 'pending',
                         '', f'F{feature+1}', stage))
    number = len(steps) + 1
    steps.append(WorkflowMicrostep(number, 'Write documentation', 'Document public interface',
                 'complete' if number <= done else 'in_progress' if number == done + 1 else 'pending', ''))
    result = WorkflowProgress((('Write code', 'complete' if done >= features * 3 else 'in_progress'),
                               ('Write documentation', 'complete' if done == number else 'pending')), tuple(steps))
    print(result)
    return result


def train_stages(history, *, tasks=3, features=1, late=False, pause=False, effort='high', model='model', code_seconds=300, start_task=0, unknown_start=False):
    """Observe completed workflows with independently known stage durations.

    Parameters: history - isolated public store; tasks - independent task count;
        features - cycles per task; late - miss the first implementation action's start;
        pause - pause each first action for an hour; effort - reasoning selector; model - model selector;
        code_seconds - independently measured implementation duration; start_task - first independent task index;
        unknown_start - begin monitoring after the first test action may have started.
    Returns: None.
    """
    print(f'history={history} tasks={tasks} features={features} late={late} pause={pause} effort={effort} model={model} code_seconds={code_seconds} start_task={start_task} unknown_start={unknown_start}')
    durations = [30, code_seconds, 60] * features + [30]
    for task in range(start_task, start_task + tasks):
        elapsed = 0
        completed = 1 if late else 0
        delay = 0
        history.observe(f'{model}-{effort}-{code_seconds}-{task}', stage_plan(completed, features), working=True,
                        now=NOW, project='/project', kind='codex', model=model, effort=effort,
                        run_started_at=NOW - timedelta(hours=1) if late or unknown_start else NOW)
        for index in range(completed, len(durations)):
            for spent in range(10, durations[index] + 1, 10):
                elapsed += 10
                if pause and index == 0 and spent == 10:
                    history.observe(f'{model}-{effort}-{code_seconds}-{task}', stage_plan(index, features), working=False,
                                    now=NOW + timedelta(seconds=elapsed), project='/project', kind='codex',
                                    model=model, effort=effort, run_started_at=NOW)
                    delay += 3600
                    history.observe(f'{model}-{effort}-{code_seconds}-{task}', stage_plan(index, features), working=True,
                                    now=NOW + timedelta(seconds=elapsed + delay), project='/project', kind='codex',
                                    model=model, effort=effort, run_started_at=NOW)
                completed = index + 1 if spent == durations[index] else index
                history.observe(f'{model}-{effort}-{code_seconds}-{task}', stage_plan(completed, features),
                                working=completed < len(durations), now=NOW + timedelta(seconds=elapsed + delay),
                                project='/project', kind='codex', model=model, effort=effort,
                                run_started_at=NOW - timedelta(hours=1) if late or unknown_start else NOW)
    print(None)


def predict(history, done=0, **kwargs):
    """Forecast through the public interface on the seeded selector cohort.

    Parameters: history - public store; done - completed actions; kwargs - additional timing observations.
    Returns: whole-workflow and feature forecasts.
    """
    print(f'history={history} done={done} kwargs={kwargs}')
    result = history.estimate(stage_plan(done), project='/project', kind='codex', model='model', effort='high', **kwargs)
    print(result)
    return result


def test_learned_stage_costs_preserve_expensive_implementation_after_fast_tests(tmp_path):
    """Forecast real remaining stage costs rather than equal plan-row counts.

    Parameters: tmp_path - isolated timing state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history)
    restored = TaskTimeHistory(tmp_path)
    initial = predict(restored)
    after_tests = predict(restored, 1, observed_active_seconds=30, observed_completed_steps=1)
    assert after_tests['remaining_seconds'] == 390
    assert initial['remaining_seconds'] == 420  # tests30 + code300 + delivery60 + docs30
    assert initial['history_kind'] == 'workflow stages'
    assert initial['stage_sample_counts'] == {'Write code/3.1': 3, 'Write code/3.2': 3,
                                               'Write code/3.3': 3, 'Write documentation': 3}
    assert initial['feature_estimates']['F1']['remaining_seconds'] == 390
    assert after_tests['pace_multiplier'] == 1
    assert after_tests['feature_estimates']['F1']['remaining_seconds'] == 360
    assert after_tests['estimated_active_seconds'] == 420
    during_code = predict(restored, 1, current_step_seconds=100,
                          observed_active_seconds=130, observed_completed_steps=1)
    assert during_code['remaining_seconds'] == 290
    assert during_code['feature_estimates']['F1']['remaining_seconds'] == 260
    assert during_code['lower_seconds'] <= 290 <= during_code['upper_seconds']
    print(None)


def test_stage_costs_require_independent_completed_tasks_and_exact_selectors(tmp_path):
    """Do not manufacture a sufficient cohort from one task's many features or foreign selectors.

    Parameters: tmp_path - fresh public store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history, tasks=1, features=4)
    result = predict(history)
    assert result['stage_sample_counts']['Write code/3.2'] == 1
    assert result['history_kind'] == 'microsteps'
    train_stages(history, effort='low')
    train_stages(history, model='other')
    unchanged = predict(history)
    assert unchanged['stage_sample_counts']['Write code/3.2'] == 1
    assert unchanged['history_kind'] == 'microsteps'
    print(None)


def test_observed_pause_does_not_inflate_stage_durations(tmp_path):
    """Persist active stage costs while excluding hour-long pauses.

    Parameters: tmp_path - isolated state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history, pause=True)
    result = predict(TaskTimeHistory(tmp_path))
    assert result['remaining_seconds'] == 420
    assert result['stage_sample_counts']['Write code/3.1'] == 3
    print(None)


def test_late_observer_learns_only_actions_with_observed_starts(tmp_path):
    """Reject a partial first implementation interval and learn later fully measured actions.

    Parameters: tmp_path - independent local history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history, late=True)
    result = predict(TaskTimeHistory(tmp_path), 1)
    assert result['stage_sample_counts'].get('Write code/3.2', 0) == 0
    assert result['stage_sample_counts']['Write code/3.3'] == 3
    assert result['stage_sample_counts']['Write documentation'] == 3
    assert result['sample_count'] == 3  # unknown prefix cannot become a whole-task sample
    print(None)


@pytest.mark.parametrize('change', ['gap', 'effort', 'scope', 'stage', 'backwards'])
def test_unknown_or_relabelled_intervals_cannot_train_stage_costs(tmp_path, change):
    """Discard interrupted stage measurements without damaging completed history.

    Parameters: tmp_path - fresh storage; change - invalidating observation transition.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} change={change}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        session = f'bad-{task}'
        history.observe(session, stage_plan(), working=True, now=NOW, project='/project',
                        kind='codex', model='model', effort='high', run_started_at=NOW)
        modified = stage_plan(1)
        if change == 'scope':
            modified = replace(modified, microsteps=tuple(replace(s, action='Changed '+s.action) for s in modified.microsteps))
        if change == 'stage':
            modified = replace(modified, microsteps=(replace(modified.microsteps[0], stage='3.2'), *modified.microsteps[1:]))
        if change == 'backwards':
            history.observe(session, modified, working=True, now=NOW+timedelta(seconds=20),
                            project='/project', kind='codex', model='model', effort='high')
            modified = stage_plan()
        history.observe(session, modified, working=True,
                        now=NOW+timedelta(seconds=100 if change == 'gap' else 30), project='/project',
                        kind='codex', model='model', effort='low' if change == 'effort' else 'high')
        # A terminal multi-action jump cannot invent per-stage durations.
        history.observe(session, replace(modified, tasks=tuple((p, 'complete') for p,_ in modified.tasks),
                        microsteps=tuple(replace(s, status='complete') for s in modified.microsteps)),
                        working=False, now=NOW+timedelta(seconds=120 if change == 'gap' else 50),
                        project='/project', kind='codex', model='model', effort='low' if change == 'effort' else 'high')
        result = predict(history)
        assert result['stage_sample_counts'] == {}
        assert result['sample_count'] == 3
    print(None)


def test_long_implementation_renews_its_tail_without_slowing_delivery(tmp_path):
    """Adapt an overlong code action while retaining measured quick delivery and docs.

    Parameters: tmp_path - isolated trained history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history)
    overrun = predict(history, 1, current_step_seconds=600)
    later = predict(history, 1, current_step_seconds=1200)
    assert overrun['remaining_seconds'] == 490  # renewed code400 + delivery60 + docs30
    assert later['remaining_seconds'] == 690  # renewed code600 + delivery60 + docs30
    assert overrun['tail_exceeded'] is True
    assert overrun['confidence'] == 'low'
    assert later['remaining_seconds'] > overrun['remaining_seconds']
    assert overrun['feature_estimates']['F1']['remaining_seconds'] == 460
    print(None)


def test_learned_stage_costs_generalize_to_more_features(tmp_path):
    """Predict a held-out two-feature plan using measured owners rather than copied task totals.

    Parameters: tmp_path - isolated timing state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history)
    result = history.estimate(stage_plan(features=2), project='/project', kind='codex', model='model', effort='high')
    assert result['remaining_seconds'] == 810  # two (30+300+60) cycles and one 30s README
    assert result['feature_estimates']['F1']['remaining_seconds'] == 390
    assert result['confidence'] == 'low'
    print(None)


def test_pending_workflow_and_repeated_finish_do_not_manufacture_stage_votes(tmp_path):
    """Keep completed-action records unverified until task completion and deduplicate later refreshes.

    Parameters: tmp_path - independent public store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    history.observe('pending', stage_plan(), working=True, now=NOW, project='/project', kind='codex',
                    model='model', effort='high', run_started_at=NOW)
    history.observe('pending', stage_plan(1), working=True, now=NOW+timedelta(seconds=30),
                    project='/project', kind='codex', model='model', effort='high')
    assert predict(history)['stage_sample_counts'] == {}
    train_stages(history)
    before = predict(history)
    train_stages(history)  # same ids and scope must not create extra independent votes
    after = predict(history)
    assert after['stage_sample_counts'] == before['stage_sample_counts']
    assert after['remaining_seconds'] == before['remaining_seconds'] == 420
    assert after['sample_count'] == before['sample_count'] == 6
    print(None)


def test_sparse_stage_cohort_stays_low_confidence_with_large_total_history(tmp_path):
    """Expose sparse stage evidence even when many whole-task samples exist.

    Parameters: tmp_path - isolated store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    for index in range(12):
        history.record_completed(f'seed-{index}', seconds=240, units=4,
                                 project='/project', kind='codex', model='model', effort='high')
    train_stages(history)
    result = predict(history)
    assert result['sample_count'] == 15
    assert result['stage_sample_counts']['Write code/3.2'] == 3
    assert result['confidence'] == 'low'
    print(None)


def test_variable_stage_costs_use_typical_point_forecast_and_conservative_bounds(tmp_path):
    """Use the typical independent implementation duration for the point forecast.

    Parameters: tmp_path - independent timing database.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for duration in (300, 600, 1500):
        train_stages(history, tasks=1, code_seconds=duration)
    result = predict(history)
    assert result['remaining_seconds'] == 720  # test30 + typical implementation median600 + delivery60 + docs30
    assert result['stage_sample_counts']['Write code/3.2'] == 3
    assert result['action_estimates'][1]['owner'] == 'Write code/3.2'
    assert result['action_estimates'][1]['seconds'] == 600
    assert result['feature_estimates']['F1']['remaining_seconds'] == 690
    assert result['lower_seconds'] <= 720
    # The uncertainty envelope still covers the slower upper-quartile sum: test30 + Q3 1050 + delivery60 + docs30.
    assert result['upper_seconds'] >= 1170
    print(None)


def test_bulk_completion_does_not_invent_per_stage_durations(tmp_path):
    """Retain trustworthy whole-task timing without splitting an unobserved multi-action transition.

    Parameters: tmp_path - isolated task history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for task in range(3):
        for second, done in ((0, 0), (20, 0), (40, 4)):
            history.observe(f'bulk-{task}', stage_plan(done), working=done < 4,
                            now=NOW+timedelta(seconds=second), project='/project', kind='codex',
                            model='model', effort='high', run_started_at=NOW)
    result = predict(history)
    assert result['stage_sample_counts'] == {}
    assert result['sample_count'] == 6
    assert result['history_kind'] == 'microsteps'
    print(None)


def test_stage_predictions_flow_through_publisher_and_existing_panel(tmp_path, monkeypatch):
    """Share measured stage and feature horizons with the exact-plan terminal consumer.

    Parameters: tmp_path - isolated private plan and history; monkeypatch - tracker state environment.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    from agent_task_estimation import attach_task_estimates, read_plan_estimate
    from kitty_outline_helper import WorkflowProgressSpec
    state = tmp_path / 'state'
    history = TaskTimeHistory(state)
    seed(history)
    train_stages(history)
    plan = tmp_path / 'tmp' / 'workflow' / 'stage-session.md'
    plan.parent.mkdir(parents=True)
    measured = stage_plan(1)
    source = '## Tasks\n' + ''.join(f'| {i} | {phase} | {status} | observed |\n'
             for i, (phase, status) in enumerate(measured.tasks, 1)) + '## Microsteps\n'
    source += ''.join(f'| {s.step} | {s.phase} | {s.feature or "-"} | {s.stage or "-"} | {s.action} | {s.status} | measured |\n'
                      for s in measured.microsteps)
    plan.write_text(source)
    row = {'id': 'stage-session', 'tmux_name': 'acc-stages', 'project_path': str(tmp_path), 'kind': 'codex',
           'launch_env': {'ACC_WORKFLOW_FILE': str(plan), 'CODEX_AGENT_MODEL_NAME': 'model',
                          'CODEX_AGENT_REASONING_EFFORT': 'high'}}
    snapshot = {'entries': [{'tmux_name': 'acc-stages', 'run_active': True}]}
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW)
    result = snapshot['entries'][0]['task_time_estimate']
    assert result['remaining_seconds'] == 390
    assert result['feature_estimates']['F1']['remaining_seconds'] == 360
    assert result['history_kind'] == 'workflow stages'
    assert snapshot['workflow_estimates'][str(plan)] == result
    import json
    monkeypatch.setenv('CODEX_AGENT_TRACKER_STATE_DIR', str(state))
    (state / 'agent_status_snapshot.json').write_text(json.dumps(snapshot))
    assert read_plan_estimate(plan) == result
    spec = WorkflowProgressSpec(measured.tasks, measured.microsteps, estimate_label=result['label'],
                                feature_estimates=result['feature_estimates'],
                                code_summaries=({'number': '3.2', 'status': 'in_progress', 'summary': 'Improve estimates'},))
    assert spec.text().splitlines()[1] == '3 · Improve estimates · ~6m left'
    assert '~7m left' in spec.text().splitlines()[0]
    print(None)


def test_stage_learning_does_not_apply_cheap_delivery_bias_to_implementation(tmp_path):
    """Keep calibrated average-action errors from shortening already measured stage costs.

    Parameters: tmp_path - isolated public store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history)
    train_stages(history, start_task=3, features=2)
    after_tests = TaskTimeHistory(tmp_path).estimate(stage_plan(1, features=2), project='/project',
                  kind='codex', model='model', effort='high', observed_active_seconds=30, observed_completed_steps=1)
    assert after_tests['remaining_seconds'] == 780
    assert after_tests['stage_sample_counts']['Write code/3.2'] == 6
    assert after_tests['calibration_multiplier'] == 1
    print(None)


def test_unknown_test_cost_cannot_shrink_known_implementation_profile(tmp_path):
    """Protect known slow code when initial test durations lack trustworthy stage samples.

    Parameters: tmp_path - independent public store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path)
    seed(history)
    train_stages(history, unknown_start=True)
    result = predict(TaskTimeHistory(tmp_path), 1, observed_active_seconds=30, observed_completed_steps=1)
    assert result['stage_sample_counts'].get('Write code/3.1', 0) == 0
    assert result['stage_sample_counts']['Write code/3.2'] == 3
    assert result['remaining_seconds'] == 390
    assert result['pace_multiplier'] == 1
    assert result['feature_estimates']['F1']['remaining_seconds'] == 360
    print(None)
