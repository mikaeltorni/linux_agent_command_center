"""Public feature-cycle display checks; run pytest tests/test_workflow_feature_cycle.py."""

from unittest.mock import MagicMock

import pytest

from agent_workflow_status import read_workflow_progress
from acc_model_status_bar import agent_workflow_payload
from kitty_outline_helper import WorkflowProgressSpec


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
    assert progress.label == f'{stage} {title} · parser · {done} out of 6'
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps).text() == progress.label
    print(None)


def test_next_feature_and_live_session_isolation(tmp_path):
    """Restart numbering for the next feature and refresh only its own session.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    first = cycle_plan(tmp_path, stage='3.3', name='first')
    second = cycle_plan(tmp_path, stage='3.1', second=True, name='second')
    assert read_workflow_progress(first).label == '3.3 Commit · parser · 2 out of 6'
    assert read_workflow_progress(second).label == '3.1 Write tests · integration · 3 out of 6'
    cycle_plan(tmp_path, stage='3.2', second=True, name='first')
    assert read_workflow_progress(first).label == '3.2 Write code · integration · 4 out of 6'
    assert read_workflow_progress(second).label == '3.1 Write tests · integration · 3 out of 6'
    print(None)


def test_pending_substep_then_documentation_and_complete(tmp_path):
    """Select the next real action and enter documentation after all code actions.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path)
    path.write_text(path.read_text().replace('| in_progress | observed |', '| pending | observed |'))
    assert read_workflow_progress(path).label == '3.2 Write code · parser · 1 out of 6'
    source = path.read_text().replace('| pending | observed |', '| complete | observed |')
    source = source.replace('| Write code | in_progress |', '| Write code | complete |').replace('| Write documentation | pending |', '| Write documentation | in_progress |')
    path.write_text(source)
    assert read_workflow_progress(path).label == '4 Write documentation · 0 out of 1'
    path.write_text(source.replace('in_progress', 'complete').replace('pending', 'complete'))
    assert read_workflow_progress(path).label == 'Complete'
    print(None)


@pytest.mark.parametrize('row', [
    '| 8 | Write code | parser | 3.9 | Invalid stage | pending | later |',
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
    assert progress.label == '3.2 Write code · parser · 1 out of 6'
    assert path.read_text() == before + row + '\n'
    print(None)


def test_feature_groups_and_teal_code_blocks(tmp_path):
    """Separate features visually while keeping their three substep blocks together.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage='3.3'))
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(280)
    assert len(rectangles) == 9
    assert [r[2] for r in rectangles[2:5]] == [(55, 211, 190), (55, 211, 190), (255, 198, 79)]
    assert [rectangles[i + 1][0] - rectangles[i][0] - rectangles[i][1] for i in range(8)] == [7, 7, 2, 2, 5, 2, 2, 7]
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
    """Publish the same numbered caption and feature identity to the task menu.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path)
    entry = {'id': 'session', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(path)}}
    payload = agent_workflow_payload(entry)
    assert payload['label'] == '3.2 Write code · parser · 1 out of 6'
    assert (payload['completed'], payload['total'], payload['phase_completed'], payload['phase_total']) == (3, 9, 1, 6)
    assert payload['segments'][3] == {'phase': 'Write code', 'status': 'in_progress', 'feature': 'parser', 'stage': '3.2'}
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
    args = xft.XftDrawStringUtf8.call_args.args
    assert args[4] == helper.BANNER_PAD_Y + 11 + 14
    assert args[5] == '3.2 Write code · parser · 1 out of 6'.encode()
    print(None)
