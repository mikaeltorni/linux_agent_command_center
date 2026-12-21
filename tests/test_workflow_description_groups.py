"""Public reader and panel regressions for feature description groups."""

from unittest.mock import MagicMock

import pytest

import workflow_code_summaries as summaries
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_code_summaries import ImmediateExecutor
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section


@pytest.mark.parametrize('stage,second,expected', [
    ('3.1', False, ['3 · Shared terminal classification filter', '', 'Todo:',
                    '4 · Tmux restore binding fix']),
    ('3.2', False, ['3 · Shared terminal classification filter', '', 'Todo:',
                    '4 · Tmux restore binding fix']),
    ('3.3', False, ['', 'Todo:', '4 · Tmux restore binding fix', '', 'Completed:',
                    '3 · Shared terminal classification filter']),
    ('3.1', True, ['4 · Tmux restore binding fix', '', 'Completed:',
                   '3 · Shared terminal classification filter']),
    ('3.2', True, ['4 · Tmux restore binding fix', '', 'Completed:',
                   '3 · Shared terminal classification filter']),
])
def test_current_todo_completed_from_real_code_status(tmp_path, monkeypatch, stage, second, expected):
    """Render the screenshot layout and move finished code into the completed group.

    Parameters: tmp_path - independent workflow/cache; monkeypatch - offline LLM;
        stage - active substep; second - whether next feature has begun; expected - required rows.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} stage={stage} second={second} expected={expected}')
    plan = cycle_plan(tmp_path, stage=stage, second=second)
    generate = MagicMock(side_effect=['Shared terminal classification filter', 'Tmux restore binding fix'])
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    original = plan.read_bytes()
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, estimate_label='~9m left', code_summaries=rows)
    stage_lines = expected_stage_section(progress)
    grouped = [expected[0], *stage_lines, *expected[1:]] if expected[0] else [*stage_lines, *expected]
    assert spec.text().splitlines() == [progress.label + ' · ~9m left', *grouped]
    assert spec.text() == spec.text()
    assert reader.read(plan) == rows
    assert generate.call_count == 2
    assert plan.read_bytes() == original
    print(None)


def test_grouping_updates_without_regenerating_descriptions(tmp_path, monkeypatch):
    """Move cached descriptions through current, Todo and Completed using status alone.

    Parameters: tmp_path - isolated workflow/cache; monkeypatch - offline LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    plan = cycle_plan(tmp_path, stage='3.1')
    generate = MagicMock(side_effect=['Shared terminal classification filter', 'Tmux restore binding fix'])
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    reader.read(plan)
    cycle_plan(tmp_path, stage='3.1', second=True)
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text().splitlines()[1:] == [
        '4 · Tmux restore binding fix', *expected_stage_section(progress),
        '', 'Completed:', '3 · Shared terminal classification filter']
    plan.write_text(plan.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text().splitlines() == [
        *expected_stage_section(progress)[1:], '',
        'Completed:', '3 · Shared terminal classification filter',
        '4 · Tmux restore binding fix']
    assert generate.call_count == 2
    print(None)


def test_unavailable_skipped_and_awaiting_descriptions_preserve_caption(tmp_path):
    """Keep empty or stale panels clear and omit skipped descriptions from every group.

    Parameters: tmp_path - independent workflow.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage='3.1'))
    rows = ({'number': '3.2', 'status': 'pending', 'summary': ''},
            {'number': '4.2', 'status': 'skipped', 'summary': 'Skipped feature'})
    assert '\n'.join([progress.label, *expected_stage_section(progress)]) == (
        WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text())
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows,
                                awaiting_plan=True).text() == 'Awaiting plan'
    print(None)


def test_whole_description_numbers_preserve_cache_and_multidigit_features(tmp_path, monkeypatch):
    """Keep whole feature numbers and cache identity when previewing a long history.

    Parameters: tmp_path - isolated workflow/cache; monkeypatch - offline LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    plan = cycle_plan(tmp_path, stage='3.1')
    source = plan.read_text().split('| 1 | Write code |')[0]
    for index in range(15):
        for offset, stage in enumerate(('3.1', '3.2', '3.3')):
            status = 'complete' if index < 14 else 'pending'
            source += f'| {index*3+offset+1} | Write code | F{index+1} | {stage} | Feature {index+1} | {status} | observed |\n'
    plan.write_text(source)
    generate = MagicMock(side_effect=lambda action, project: action)
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    expected = [progress.label, '17 · Feature 15', *expected_stage_section(progress),
                '', 'Completed:',
                '14 · Feature 12', '15 · Feature 13', '16 · Feature 14', '… 11 earlier completions']
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows)
    assert spec.text().splitlines() == expected
    assert progress.label == '17.1 Write tests · 42 out of 45'
    assert rows[-1]['number'] == '17.2'
    assert reader.read(plan) == rows
    assert generate.call_count == 15
    assert plan.read_text() == source
    print(None)


def test_current_only_omits_both_empty_groups(tmp_path, monkeypatch):
    """Show only the current caption and description when no other features exist.

    Parameters: tmp_path - isolated workflow/cache; monkeypatch - offline LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    plan = cycle_plan(tmp_path, stage='3.1')
    plan.write_text('\n'.join(line for line in plan.read_text().splitlines() if '| integration |' not in line))
    generate = MagicMock(return_value='Active feature')
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text()
    assert text.splitlines() == [progress.label, '3 · Active feature', *expected_stage_section(progress)]
    assert generate.call_count == 1
    print(None)


def test_screenshot_finished_list_keeps_bar_and_shrinks_panel(tmp_path, monkeypatch):
    """Hide redundant empty rows in the finished screenshot and paint its populated list.

    Parameters: tmp_path - independent completed plan; monkeypatch - mock X11 drawing.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    plan = cycle_plan(tmp_path)
    plan.write_text(plan.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    progress = read_workflow_progress(plan)
    rows = ({'number': '3.2', 'status': 'complete', 'summary': 'Workflow progress cache restore'},
            {'number': '4.2', 'status': 'complete', 'summary': 'Render feature numbers'})
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows)
    expected = [*expected_stage_section(progress)[1:], '',
                'Completed:', '3 · Workflow progress cache restore', '4 · Render feature numbers']
    assert spec.text().splitlines() == expected
    assert not spec.text().startswith('\n') and not spec.text().endswith('\n')
    display = MagicMock()
    display.text_extents.return_value = (240, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'finished', align='right', y_offset=42)
    banner.spec = spec
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=1)
    assert display.place.call_args.args[4] == 14 + len(expected) * 14 + 2 * helper.BANNER_PAD_Y
    assert [call.args[5] for call in xft.XftDrawStringUtf8.call_args_list] == [s.encode() for s in expected]
    assert len(display.paint_progress.call_args.args[1]) == 4
    # A finished plan without available feature labels still needs its status.
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps).text().splitlines() == [
        'Complete', *expected_stage_section(progress)]
    print(None)


@pytest.mark.parametrize('second', [False, True])
def test_repository_scope_survives_description_group_changes(tmp_path, monkeypatch, second):
    """Show the full edit scope for the active, Todo and Completed features.

    Parameters: tmp_path - isolated plan and cache; monkeypatch - offline label generator;
        second - whether the first repository's change is complete.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} second={second}')
    plan = cycle_plan(tmp_path, stage='3.2', second=second)
    first = 'Update scripts/parser.py and tests/test_parser_argument_validation.py'
    next_action = 'Update README.md and docs/installation.md'
    plan.write_text(plan.read_text().replace('| parser |', '| parser-repo/metadata |')
                    .replace('| integration |', '| integration-repo/metadata |')
                    .replace(r'3.2 | Update parser \| dispatch', f'3.2 | {first}', 1)
                    .replace(r'3.2 | Update parser \| dispatch', f'3.2 | {next_action}', 1))
    generate = MagicMock(return_value='Metadata gap closure')
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    progress = read_workflow_progress(plan)
    rendered = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=reader.read(plan))
    first_line = f'3 · parser-repo · {first}'
    second_line = f'4 · integration-repo · {next_action}'
    group = ['', 'Completed:', first_line] if second else ['', 'Todo:', second_line]
    expected = [second_line if second else first_line, *expected_stage_section(progress), *group]
    assert rendered.text().splitlines()[1:] == expected
    generate.assert_not_called()
    print(None)


def test_workflow_banner_wraps_long_edit_paths(monkeypatch):
    """Keep an authored description visible within a narrow terminal.

    Parameters: monkeypatch - isolated X11 bindings for the completed panel's click grab.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper

    description = 'parser-repo · Update scripts/parser.py and tests/test_parser_argument_validation.py'
    monkeypatch.setattr(helper, '_X11', MagicMock())
    display = MagicMock()
    display.text_extents.side_effect = lambda line: (len(line) * 8, 14, 11)
    banner = helper.TerminalBannerHost(display, 'scope')
    banner.spec = WorkflowProgressSpec((('Write code', 'complete'),), code_summaries=(
        {'number': '3.2', 'status': 'complete', 'summary': description},
    ))
    banner.win = 10
    banner._ensure_window = MagicMock(return_value=True)
    banner._paint = MagicMock()
    banner.place(100, 200, 410, 4, None, None, now=1)
    lines = banner._paint.call_args.args[0].splitlines()
    assert f'3 · {description}' in ' '.join(lines)
    assert len(lines) > 2
    assert all(len(line) * 8 <= 380 for line in lines)
    print(None)


def test_long_documentation_history_leaves_room_for_pending_actions(tmp_path):
    """Preview next actions and recent distinct completions in a retained plan.

    Parameters: tmp_path - independent Markdown plan.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    plan = cycle_plan(tmp_path)
    source = plan.read_text().split('| 7 | Write documentation |', 1)[0]
    for index in range(1, 10):
        source += f'| {2*index+5} | Write documentation | - | - | Document change {index} | complete | checked |\n'
        source += f'| {2*index+6} | Write documentation | - | - | Commit README | complete | recorded |\n'
    for index in range(1, 7):
        source += f'| {index+24} | Write documentation | - | - | Verify next change {index} | pending | |\n'
    plan.write_text(source)
    progress = read_workflow_progress(plan)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    assert spec.text().splitlines() == [
        '3.2 Write code · 1 out of 6', *expected_stage_section(progress),
        '', 'Todo:', 'Verify next change 1', 'Verify next change 2', 'Verify next change 3', '… 3 more pending',
        '', 'Completed:', 'Document change 8', 'Document change 9', 'Commit README ×9', '… 7 earlier completions',
    ]
    assert progress.phase_counts('Write documentation') == (18, 24)
    assert spec.text(details=False) == progress.label

    # A later code completion must be visible even when earlier docs fill the preview.
    code_row = next(line for line in source.splitlines() if '| integration | 3.2 |' in line)
    source = source.replace(code_row + '\n', '')
    source += code_row.replace('| 5 |', '| 31 |', 1).replace('| pending |', '| complete |') + '\n'
    plan.write_text(source)
    progress = read_workflow_progress(plan)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=(
        {'number': '4.2', 'status': 'complete', 'summary': 'Later integration change'},
    ))
    assert spec.text().splitlines()[-4:] == [
        'Document change 9', 'Commit README ×9', '4 · Later integration change', '… 8 earlier completions',
    ]
    assert plan.read_text() == source
    print(None)
