"""Public feature-cycle display checks; run pytest tests/test_workflow_feature_cycle.py."""

from unittest.mock import MagicMock

import pytest

from agent_workflow_status import read_workflow_progress
from acc_model_status_bar import agent_workflow_payload
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_stage_segments import expected_stage_section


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


@pytest.mark.parametrize('stage,title,done', [('3.1', 'Write tests', 0), ('3.2', 'Write code', 1), ('3.3', 'Commit', 2)])
def test_numbered_caption_and_feature_fields(tmp_path, stage, title, done):
    """Show each numbered substep with its current feature and real code counts.

    Parameters: tmp_path - isolated project; stage - active substep; title - caption;
        done - independently expected completed code actions.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} stage={stage} title={title} done={done}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage=stage))
    assert progress.stage == 'Write code'
    assert [(s.feature, s.stage) for s in progress.microsteps[:3]] == [('parser', '3.1'), ('parser', '3.2'), ('parser', '3.3')]
    assert progress.microsteps[0].action == 'Update parser | dispatch'
    assert progress.phase_counts('Write code') == (done, 6)
    assert progress.counts == (done + 2, 9)
    assert progress.label == f'{stage} {title} · {done} out of 6'
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps).text().splitlines() == [
        progress.label, *expected_stage_section(progress)]
    print(None)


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


def test_feature_groups_and_teal_code_blocks(tmp_path):
    """Give each feature its own teal block divided into numbered steps.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage='3.3'))
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(280)
    assert len(rectangles) == 9
    assert [r[2] for r in rectangles[2:8]] == [(55, 211, 190)] * 3 + [(32, 87, 82)] * 3
    assert [rectangles[i + 1][0] - rectangles[i][0] - rectangles[i][1] for i in range(8)] == [
        7, 7, 2, 2, 7, 2, 2, 7]
    assert rectangles[-1][0] + rectangles[-1][1] == 280
    print(None)


@pytest.mark.parametrize('width', [1, 20, 120, 280])
def test_cycle_blocks_stay_inside_available_pixels(tmp_path, width):
    """Keep new feature groups disjoint and bounded in narrow terminals.

    Parameters: tmp_path - isolated project; width - available bar pixels.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} width={width}')
    progress = read_workflow_progress(cycle_plan(tmp_path))
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(width)
    assert rectangles
    assert all(0 <= left and size > 0 and left + size <= width for left, size, _ in rectangles)
    assert all(a[0] + a[1] <= b[0] for a, b in zip(rectangles, rectangles[1:]))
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
        'phase': 'Write code', 'status': 'in_progress', 'feature': 'parser',
        'steps': {'3.1': 'complete', '3.2': 'in_progress', '3.3': 'pending'},
        'label': 'Write code', 'description': '✓ Tests · ▶ Implementation · ○ Commit',
    }
    print(None)


def test_numbered_caption_is_painted_below_bar(tmp_path, monkeypatch):
    """Paint the complete numbered caption below the real progress rectangles.

    Parameters: tmp_path - isolated project; monkeypatch - isolated X11 substitutes.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    progress = read_workflow_progress(cycle_plan(tmp_path))
    display = MagicMock()
    display.text_extents.return_value = (240, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'n1', align='right', y_offset=42)
    banner.spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=1)
    display.paint_progress.assert_called_once()
    first = xft.XftDrawStringUtf8.call_args_list[0].args
    assert first[4] == helper.BANNER_PAD_Y + 11 + helper.WORKFLOW_TEXT_OFFSET
    assert first[5] == '3.2 Write code · 1 out of 6'.encode()
    print(None)


@pytest.mark.parametrize('feature_index,major', [(1, 3), (2, 4), (15, 17)])
@pytest.mark.parametrize('stage,title,substeps_done', [
    ('3.1', 'Write tests', 0), ('3.2', 'Write code', 1), ('3.3', 'Commit', 2),
])
def test_later_feature_numbers_reach_terminal_and_menu(tmp_path, feature_index, major, stage, title, substeps_done):
    """Number fifteen feature cycles independently of raw stage and step IDs.

    Parameters: tmp_path - isolated project; feature_index - active feature ordinal;
        major - independently expected display number; stage - plan substep;
        title - expected action name; substeps_done - completed actions in this cycle.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} feature_index={feature_index} major={major} stage={stage} title={title} substeps_done={substeps_done}')
    path = cycle_plan(tmp_path)
    source = path.read_text().split('## Microsteps')[0]
    source += '## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n'
    # Setup rows and sparse IDs must not be confused with feature numbers.
    source += '| 10 | Establish worktree | - | - | Isolate checkout | complete | verified |\n'
    source += '| 20 | Plan | - | - | Record scope | complete | saved |\n'
    for index in range(1, 16):
        feature = 'concise-testing-gates' if index == 15 else f'feature-{index}'
        for substep_index, substep in enumerate(('3.1', '3.2', '3.3')):
            status = ('complete' if index < feature_index or
                      (index == feature_index and substep_index < substeps_done) else
                      'in_progress' if index == feature_index and substep == stage else 'pending')
            source += f'| {index * 100 + substep_index} | Write code | {feature} | {substep} | Deliver feature | {status} | observed |\n'
    source += '| 2000 | Write documentation | - | - | Write README | pending | later |\n'
    path.write_text(source)
    feature = 'concise-testing-gates' if feature_index == 15 else f'feature-{feature_index}'
    done = (feature_index - 1) * 3 + substeps_done
    expected = f'{major}.{stage[-1]} {title} · {done} out of 45'
    progress = read_workflow_progress(path)
    assert progress.label == expected
    assert progress.phase_counts('Write code') == (done, 45)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, estimate_label='~3m left')
    assert spec.text().splitlines() == [
        f'{expected} · ~3m left', *expected_stage_section(progress)]
    entry = {'id': 'session', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(path)}}
    payload = agent_workflow_payload(entry)
    assert payload['label'] == expected
    code_segments = [segment for segment in payload['segments'] if segment['phase'] == 'Write code']
    markers = [
        '▶' if stage == substep else '✓' if feature_index == 15 and substep < stage else '○'
        for substep in ('3.1', '3.2', '3.3')
    ]
    description = f'{markers[0]} Tests · {markers[1]} Implementation · {markers[2]} Commit'
    assert [segment['feature'] for segment in code_segments] == [
        *(f'feature-{index}' for index in range(1, 15)), 'concise-testing-gates']
    assert [segment['status'] for segment in code_segments] == [
        *['complete'] * (feature_index - 1), 'in_progress', *['pending'] * (15 - feature_index)]
    assert code_segments[feature_index - 1]['steps'] == {
        substep: 'in_progress' if substep == stage else 'complete' if substep < stage else 'pending'
        for substep in ('3.1', '3.2', '3.3')}
    assert f'▶ Write code · {description}' in spec.text().splitlines()
    assert path.read_text() == source
    # With no active marker, the first pending action keeps the same number.
    path.write_text(source.replace('| in_progress | observed |', '| pending | observed |'))
    assert read_workflow_progress(path).label == expected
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
