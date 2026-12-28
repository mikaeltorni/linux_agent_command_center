"""Public feature-cycle display checks; run pytest tests/test_workflow_feature_cycle.py."""


import pytest

from agent_workflow_status import read_workflow_progress
from acc_model_status_bar import agent_workflow_payload


def cycle_plan(tmp_path, stage='3.2', second=False, name='session'):
    """Save an independent plan with two consecutive feature cycles.

    Parameters: tmp_path - isolated project; stage - active numbered substep;
        second - whether the second feature is active; name - private session ID.
    Returns: the absolute saved session-plan path.
    """
    print(f'tmp_path={tmp_path} stage={stage} second={second} name={name}')
    source = '''# Workflow
## Goal
Deliver parsing and integration
## Enabled skills
workflow
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Establish worktree | complete | isolated |
| 2 | Plan | complete | scope |
| 3 | Write code | in_progress | features |
| 4 | Write documentation | pending | README |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
'''
    current = 'integration' if second else 'parser'
    number = 0
    for feature in ('parser', 'integration'):
        for substep in ('3.1', '3.2', '3.3'):
            number += 1
            status = ('complete' if second and feature == 'parser' else
                      'complete' if feature == current and substep < stage else
                      'in_progress' if feature == current and substep == stage else 'pending')
            source += f'| {number} | Write code | {feature} | {substep} | Update parser \\| dispatch | {status} | observed |\n'
    source += '| 7 | Write documentation | - | - | Write README | pending | later |\n'
    path = tmp_path / 'tmp' / 'workflow' / f'{name}.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    print(path)
    return path


def test_next_feature_and_live_session_isolation(tmp_path):
    """Advance numbering for the next feature and refresh only its own session.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    first = cycle_plan(tmp_path, stage='3.3', name='first')
    second = cycle_plan(tmp_path, stage='3.1', second=True, name='second')
    assert read_workflow_progress(first).label == '3.3 Commit · 2 out of 6'
    assert read_workflow_progress(second).label == '4.1 Write tests · 3 out of 6'
    cycle_plan(tmp_path, stage='3.2', second=True, name='first')
    assert read_workflow_progress(first).label == '4.2 Write code · 4 out of 6'
    assert read_workflow_progress(second).label == '4.1 Write tests · 3 out of 6'
    print(None)


def test_pending_substep_then_documentation_and_complete(tmp_path):
    """Select the next real action and enter documentation after all code actions.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path)
    path.write_text(path.read_text().replace('| in_progress | observed |', '| pending | observed |'))
    assert read_workflow_progress(path).label == '3.2 Write code · 1 out of 6'
    source = path.read_text().replace('| pending | observed |', '| complete | observed |')
    source = source.replace('| Write code | in_progress |', '| Write code | complete |').replace('| Write documentation | pending |', '| Write documentation | in_progress |')
    path.write_text(source)
    assert read_workflow_progress(path).label == '5 Write documentation · 0 out of 1'
    path.write_text(source.replace('in_progress', 'complete').replace('pending', 'complete'))
    assert read_workflow_progress(path).label == 'Complete'
    print(None)


@pytest.mark.parametrize('row', [
    '| 8 | Write code | parser | 3.00 | Invalid stage | pending | later |',
    '| 8 | Write code | | 3.1 | Missing feature | pending | later |',
    '| 8 | Write code | parser | 3.1 | | pending | later |',
    '| 8 | Unknown | parser | 3.1 | Unknown phase | pending | later |',
    '| 8 | Write code | parser | 3.1 | Unknown status | done | later |',
    '| 8 | Plan | parser | 3.1 | Wrong non-code fields | pending | later |',
    '| 6 | Write code | parser | 3.1 | Duplicate step | pending | later |',
    '| 0 | Write code | parser | 3.1 | Zero step | pending | later |',
    '| 8 | Write code | parser | 3.1 | Missing evidence | pending |',
])
def test_invalid_cycle_rows_preserve_valid_progress(tmp_path, row):
    """Ignore each malformed row while retaining the valid measured cycle.

    Parameters: tmp_path - isolated project; row - malformed additional row.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} row={row}')
    path = cycle_plan(tmp_path)
    before = path.read_text()
    path.write_text(before + row + '\n')
    progress = read_workflow_progress(path)
    assert len(progress.microsteps) == 7
    assert progress.label == '3.2 Write code · 1 out of 6'
    assert path.read_text() == before + row + '\n'
    print(None)


def test_menu_payload_retains_substep_identity(tmp_path):
    """Publish the same numbered caption and consolidated stage identity to the task menu.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path)
    entry = {'id': 'session', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(path)}}
    payload = agent_workflow_payload(entry)
    assert payload['label'] == '3.2 Write code · 1 out of 6'
    assert (payload['completed'], payload['total'], payload['phase_completed'], payload['phase_total']) == (3, 9, 1, 6)
    assert payload['segments'][2] == {
        'phase': 'Write code', 'status': 'in_progress', 'owner': 'A1', 'feature': 'parser',
        'steps': {'3.1': 'complete', '3.2': 'in_progress', '3.3': 'pending'},
        'label': 'Write code', 'description': '✓ Tests · ▶ Implementation · ○ Commit',
    }
    print(None)


def test_skipped_cycle_keeps_later_number_and_documentation_order(tmp_path):
    """Keep planned cycle numbers stable when an entire earlier cycle is skipped.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path, second=True)
    source = path.read_text().replace('| complete | observed |', '| skipped | observed |')
    path.write_text(source)
    assert read_workflow_progress(path).label == '4.2 Write code · 0 out of 2'
    source = source.replace('| in_progress | observed |', '| complete | observed |')
    source = source.replace('| pending | observed |', '| complete | observed |')
    source = source.replace('| Write code | in_progress |', '| Write code | complete |')
    source = source.replace('| Write documentation | pending |', '| Write documentation | in_progress |')
    path.write_text(source)
    assert read_workflow_progress(path).label == '5 Write documentation · 0 out of 1'
    print(None)


@pytest.mark.parametrize('phase', ['Investigate', 'Plan', 'Establish worktree', 'Write documentation'])
def test_labelled_setup_row_stays_visible(tmp_path, phase):
    """Show a non-code action whose Feature cell names the follow-up it serves.

    Parameters: tmp_path - isolated project; phase - non-code phase carrying a feature label.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} phase={phase}')
    path = cycle_plan(tmp_path)
    before = read_workflow_progress(path)
    row = f'| 8 | {phase} | background-prepare | - | Find warm scan cost | in_progress | - |\n'
    path.write_text(path.read_text() + row)
    progress = read_workflow_progress(path)
    assert len(progress.microsteps) == len(before.microsteps) + 1
    added = progress.microsteps[-1]
    assert (added.phase, added.action, added.status) == (phase, 'Find warm scan cost', 'in_progress')
    assert (added.feature, added.stage) == ('-', '-')
    print(None)
