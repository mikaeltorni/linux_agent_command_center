"""Public checks for plans that establish one worktree per feature."""

import pytest

from acc_model_status_bar import agent_workflow_payload


def feature_plan(tmp_path, statuses, setup_phase=False):
    """Save a plan whose features each begin with a 3.0 worktree row.

    Parameters: tmp_path - isolated project; statuses - feature names mapped to five step statuses;
        setup_phase - whether to keep the earlier outer Establish worktree row.
    Returns: the absolute session-plan path.
    """
    print(f'tmp_path={tmp_path} statuses={statuses} setup_phase={setup_phase}')
    phases = [('Investigate', 'complete'), ('Plan', 'complete')]
    phases += [('Establish worktree', 'complete')] if setup_phase else []
    phases += [('Write code', 'in_progress'), ('Write documentation', 'pending')]
    rows = [(feature, number, status) for feature, steps in statuses.items()
            for number, status in enumerate(steps)]
    path = tmp_path / 'tmp' / 'workflow' / 'session.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join([
        '# Workflow', '## Tasks', '| Order | Task | Status | Details |', '| --- | --- | --- | --- |',
        *(f'| {order} | {name} | {status} | - |' for order, (name, status) in enumerate(phases, start=1)),
        '## Microsteps', '| Step | Phase | Feature | Stage | Action | Status | Evidence |',
        '| --- | --- | --- | --- | --- | --- | --- |',
        *(f'| {step} | Write code | {feature} | 3.{number} | {feature} action {number} | {status} | - |'
          for step, (feature, number, status) in enumerate(rows, start=1))]) + '\n')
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


@pytest.mark.parametrize('setup_phase, major', [(False, 3), (True, 4)])
def test_worktree_is_the_first_step_of_each_feature(tmp_path, setup_phase, major):
    """Caption the worktree step under its own feature in new and earlier plan formats.

    Parameters: tmp_path - isolated project; setup_phase - whether the earlier outer row remains;
        major - expected display number of the first feature.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} setup_phase={setup_phase} major={major}')
    path = feature_plan(tmp_path, {'app/export': ['in_progress'] + ['pending'] * 4}, setup_phase)
    assert payload_for(tmp_path, path)['label'].startswith(f'{major}.0 Establish worktree ')
    path = feature_plan(tmp_path, {'app/export': ['complete'] * 5,
                                   'web/menu': ['in_progress'] + ['pending'] * 4}, setup_phase)
    assert payload_for(tmp_path, path)['label'].startswith(f'{major + 1}.0 Establish worktree ')
    print(None)
