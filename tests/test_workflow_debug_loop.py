"""Public checks for the testing step and the debug loop inside a code cycle."""

from datetime import datetime, timezone

import pytest

from acc_model_status_bar import agent_workflow_payload
from agent_task_estimation import TaskTimeHistory, _timing_actions
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from workflow_code_summaries import WorkflowCodeSummaries
from workflow_stage_segments import workflow_payload_stages, workflow_stage_segments

CLEAN = ('Write tests', 'Write code', 'Run tests', 'Commit')
LOOPED = ('Write tests', 'Write code', 'Run tests', 'Debug', 'Write code', 'Run tests', 'Commit')


def loop_plan(tmp_path, cycles, active=None):
    """Save a plan whose features have the requested number of code steps.

    Parameters: tmp_path - isolated project; cycles - feature names mapped to step counts;
        active - feature and step number in progress, or None when all steps are complete.
    Returns: the absolute session-plan path.
    """
    print(f'tmp_path={tmp_path} cycles={cycles} active={active}')
    rows, reached = [], False
    for feature, count in cycles.items():
        for number in range(1, count + 1):
            here = (feature, number) == active
            reached = reached or here
            status = 'in_progress' if here else 'pending' if reached else 'complete'
            rows.append(f'| {len(rows) + 1} | Write code | {feature} | 3.{number} | '
                        f'{feature} action {number} | {status} | - |')
    path = tmp_path / 'tmp' / 'workflow' / 'session.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join([
        '# Workflow', '## Tasks', '| Order | Task | Status | Details |', '| --- | --- | --- | --- |',
        '| 1 | Investigate | complete | read |', '| 2 | Plan | complete | scoped |',
        '| 3 | Establish worktree | complete | isolated |',
        f"| 4 | Write code | {'in_progress' if active else 'complete'} | features |",
        '| 5 | Write documentation | pending | README |',
        '## Microsteps', '| Step | Phase | Feature | Stage | Action | Status | Evidence |',
        '| --- | --- | --- | --- | --- | --- | --- |', *rows]) + '\n')
    print(path)
    return path


def payload_for(tmp_path, path):
    """Publish one plan through the taskbar payload.

    Parameters: tmp_path - isolated project; path - saved session plan.
    Returns: the public workflow payload.
    """
    print(f'tmp_path={tmp_path} path={path}')
    result = agent_workflow_payload({'id': 'session', 'project_path': str(tmp_path),
                                     'launch_env': {'ACC_WORKFLOW_FILE': str(path)}})
    print(result)
    return result


@pytest.mark.parametrize('names', [CLEAN, LOOPED, LOOPED[:-1] + LOOPED[3:]])
def test_caption_names_every_step_of_the_cycle(tmp_path, names):
    """Caption each step by its place in a clean, looped or twice-looped cycle.

    Parameters: tmp_path - isolated project; names - expected step names in order.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} names={names}')
    for number, name in enumerate(names, start=1):
        path = loop_plan(tmp_path, {'export': len(names)}, ('export', number))
        label = payload_for(tmp_path, path)['label']
        assert label.startswith(f'4.{number} {name} '), (number, label)
    print(None)


def test_bar_and_text_show_a_failed_run_and_its_repair(tmp_path):
    """Give each loop step its own bar part and mark the run that failed.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = loop_plan(tmp_path, {'export': 7}, ('export', 5))
    segment = next(s for s in payload_for(tmp_path, path)['segments'] if s['phase'] == 'Write code')
    description = ('✓ Tests · ✓ Implementation · ✗ Testing · ✓ Debugging · '
                   '▶ Implementation · ○ Testing · ○ Commit')
    assert segment['description'] == description
    assert list(segment['steps'].items()) == [
        ('3.1', 'complete'), ('3.2', 'complete'), ('3.3', 'complete'), ('3.4', 'complete'),
        ('3.5', 'in_progress'), ('3.6', 'pending'), ('3.7', 'pending')]
    restored = workflow_payload_stages([segment])[0]
    assert restored.steps == tuple(segment['steps'].items())
    assert restored.description == description
    progress = read_workflow_progress(path)
    text = ' '.join(WorkflowProgressSpec(progress.tasks, progress.microsteps).text().split())
    assert description in text
    print(None)


def test_combined_text_keeps_commit_apart_from_debugging(tmp_path):
    """Group features by step name when 3.4 commits one and debugs another.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = loop_plan(tmp_path, {'export': 4, 'import': 7}, ('import', 4))
    stage = next(s for s in workflow_stage_segments(read_workflow_progress(path)) if s.phase == 'Write code')
    assert stage.description == '✓ Tests · ○ Implementation · ○ Testing · ▶ Debugging · ○ Commit'
    assert [key for key, _status in stage.steps] == ['3.1', '3.2', '3.3', '3.4', '3.5']
    blocks = [s for s in payload_for(tmp_path, path)['segments'] if s['phase'] == 'Write code']
    assert [len(block['steps']) for block in blocks] == [4, 7]
    print(None)


@pytest.mark.parametrize('stage', ['3.00', '3.x', '4.1', '3.4 Debug', '3'])
def test_malformed_stage_is_not_measured(tmp_path, stage):
    """Ignore rows whose Stage is not a plain numbered code step.

    Parameters: tmp_path - isolated project; stage - malformed Stage cell.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} stage={stage}')
    path = loop_plan(tmp_path, {'export': 4}, ('export', 1))
    path.write_text(path.read_text().replace('| 3.4 |', f'| {stage} |'))
    assert [s.stage for s in read_workflow_progress(path).microsteps] == ['3.1', '3.2', '3.3']
    print(None)


def test_feature_summary_stays_open_until_its_tests_pass(tmp_path, monkeypatch):
    """Describe a feature by its planned change, not by a later repair.

    Parameters: tmp_path - isolated project; monkeypatch - offline summary substitute.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import workflow_code_summaries as summaries

    from test_workflow_code_summaries import ImmediateExecutor

    monkeypatch.setattr(summaries, 'summarize_code_action', lambda action, project: action)
    reader = WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    for count, active, status in ((4, 3, 'in_progress'), (4, 4, 'complete'),
                                  (7, 4, 'in_progress'), (7, 6, 'in_progress'), (7, 7, 'complete')):
        path = loop_plan(tmp_path, {'export': count}, ('export', active))
        reader.read(path)
        rows = reader.read(path)
        assert [(r['number'], r['status'], r['summary']) for r in rows] == [
            ('4.2', status, 'export action 2')], (count, active, rows)
    print(None)


def test_stage_history_separates_testing_and_debugging(tmp_path):
    """Keep commit history under its old key and time the new steps apart.

    Parameters: tmp_path - isolated project and history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = loop_plan(tmp_path, {'export': 7}, ('export', 1))
    owners = [a['owner'] for a in _timing_actions(read_workflow_progress(path)) if a['feature'] == 'export']
    assert owners == ['Write code/3.1', 'Write code/3.2', 'Write code/test', 'Write code/debug',
                      'Write code/3.2', 'Write code/test', 'Write code/3.3']
    result = TaskTimeHistory(tmp_path).observe(
        'session', read_workflow_progress(path), working=True,
        now=datetime(2026, 12, 23, tzinfo=timezone.utc), project='p', kind='k')
    assert result['status'], result
    print(None)
