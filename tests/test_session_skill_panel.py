"""Screenshot-layout checks for the final session skill list."""

from unittest.mock import MagicMock

import pytest

from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section


def test_skills_follow_completed_features_with_blank_line(tmp_path):
    """Match the screenshot's completed rows with a separated skill list at the bottom.

    Parameters: tmp_path - independent completed workflow plan.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = cycle_plan(tmp_path)
    path.write_text(path.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    progress = read_workflow_progress(path)
    rows = ({'number': '3.2', 'status': 'complete', 'summary': 'Accuracy analysis report'},
            {'number': '4.2', 'status': 'complete', 'summary': 'Timing attribution repair'})
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows,
                                loaded_skills=('prompt_engineering', 'skill2', 'skill3'))
    body = [*expected_stage_section(progress)[1:], '', 'Completed:',
            '3 · Accuracy analysis report', '4 · Timing attribution repair']
    assert spec.text().splitlines() == [
        *body, '', 'prompt_engineering, skill2, skill3']
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text().splitlines() == body
    print(None)


@pytest.mark.parametrize('awaiting_update', [False, True])
def test_startup_skills_have_separator_and_wrap(awaiting_update):
    """Keep observed skills below startup status while long lists wrap into readable lines.

    Parameters: awaiting_update - whether this is a later prompt awaiting an updated plan.
    Returns: None.
    """
    print(f'awaiting_update={awaiting_update}')
    names = tuple(f'example_skill_{index}' for index in range(12))
    spec = WorkflowProgressSpec((), awaiting_plan=True, awaiting_update=awaiting_update, loaded_skills=names)
    lines = spec.text().splitlines()
    assert lines[:2] == ['Investigate · Awaiting plan' if awaiting_update else 'Awaiting plan', '']
    assert ' '.join(lines[2:]) == ', '.join(names)
    assert all(len(line) <= 64 for line in lines[2:])
    assert WorkflowProgressSpec((), awaiting_plan=True, awaiting_update=awaiting_update).text() == lines[0]
    print(None)


def test_separated_skill_list_has_real_paint_height(monkeypatch):
    """Paint the blank row and skills inside the actual workflow panel geometry.

    Parameters: monkeypatch - replace X11 calls with deterministic offline drawing.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    display = MagicMock()
    display.text_extents.return_value = (240, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'isolated', align='right', y_offset=42)
    banner.spec = WorkflowProgressSpec((), awaiting_plan=True, loaded_skills=('prompt_engineering', 'skill2'))
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=1)
    assert [call.args[5] for call in xft.XftDrawStringUtf8.call_args_list] == [
        b'Awaiting plan', b'', b'prompt_engineering, skill2']
    assert display.place.call_args.args[4] == 14 + 3 * 14 + 2 * helper.BANNER_PAD_Y
    print(None)


@pytest.mark.parametrize('terminal_width', [180, 800])
@pytest.mark.parametrize('completed', [False, True])
@pytest.mark.parametrize('names', [
    ('prompt_engineering', 'commenting', 'testing', 'worktree', 'documentation', 'another_skill'),
    ('a_very_long_skill_name_' * 8,),
    (),
])
def test_skill_list_wraps_without_widening_panel(monkeypatch, terminal_width, completed, names):
    """Keep the status-defined box width and wrap every painted skill line within it.

    Parameters: monkeypatch - offline X11 effects; terminal_width - available terminal pixels;
        completed - show completed task descriptions instead of startup status;
        names - normal, oversized or absent skill names.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} terminal_width={terminal_width} completed={completed} names={names}')
    import kitty_outline_helper as helper
    display = MagicMock()
    display.text_extents.side_effect = lambda text: (len(text) * 8, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'wrapped', align='right', y_offset=42)
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    base = (WorkflowProgressSpec((('Write code', 'complete'),), code_summaries=(
        {'number': '4.2', 'status': 'complete', 'summary': 'A completed task controls the existing panel width'},))
        if completed else WorkflowProgressSpec((), awaiting_plan=True))
    banner.spec = base
    original_width = banner.place(100, 200, terminal_width, 4, None, None, now=1)
    original_height = display.place.call_args.args[4]
    original_lines = [call.args[5].decode() for call in xft.XftDrawStringUtf8.call_args_list]
    xft.XftDrawStringUtf8.reset_mock()
    banner.spec = helper.replace(base, loaded_skills=names)
    actual_width = banner.place(100, 200, terminal_width, 4, None, None, now=2)
    assert actual_width == original_width
    painted = [call.args[5].decode() for call in xft.XftDrawStringUtf8.call_args_list]
    if names:
        assert painted[:len(original_lines)] == original_lines
        assert painted[len(original_lines)] == ''
        skill_lines = painted[len(original_lines) + 1:]
        assert all(len(line) * 8 <= original_width - 2 * helper.BANNER_PAD_X for line in skill_lines)
        assert ''.join(skill_lines).replace(' ', '') == ','.join(names).replace(' ', '')
        assert display.place.call_args.args[4] == original_height + (len(painted) - len(original_lines)) * 14
    else:
        assert not painted
        display.place.assert_called_once()
        assert display.place.call_args.args[4] == original_height
    print(None)
