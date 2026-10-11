"""Public reader and panel regressions for feature description groups."""

from unittest.mock import MagicMock

import pytest

import workflow_code_summaries as summaries
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_code_summaries import ImmediateExecutor
from test_workflow_feature_cycle import cycle_plan


@pytest.mark.parametrize('stage,second,expected', [
    ('3.1', False, ['3 · Shared terminal classification filter', '', 'Todo:',
                    '4 · Tmux restore binding fix', '', 'Completed:']),
    ('3.2', False, ['3 · Shared terminal classification filter', '', 'Todo:',
                    '4 · Tmux restore binding fix', '', 'Completed:']),
    ('3.3', False, ['', 'Todo:', '4 · Tmux restore binding fix', '', 'Completed:',
                    '3 · Shared terminal classification filter']),
    ('3.1', True, ['4 · Tmux restore binding fix', '', 'Todo:', '', 'Completed:',
                   '3 · Shared terminal classification filter']),
    ('3.2', True, ['4 · Tmux restore binding fix', '', 'Todo:', '', 'Completed:',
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
    assert spec.text().splitlines() == [progress.label + ' · ~9m left', *expected]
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
        '4 · Tmux restore binding fix', '', 'Todo:', '', 'Completed:', '3 · Shared terminal classification filter']
    plan.write_text(plan.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    rows = reader.read(plan)
    progress = read_workflow_progress(plan)
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text().splitlines() == [
        'Complete', '', 'Todo:', '', 'Completed:', '3 · Shared terminal classification filter',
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
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text() == progress.label
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows,
                                awaiting_plan=True).text() == 'Awaiting plan'
    print(None)


def test_whole_description_numbers_preserve_cache_and_multidigit_features(tmp_path, monkeypatch):
    """Display whole feature numbers while retaining code-step cache identity and caption.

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
    expected = [progress.label, '17 · Feature 15', '', 'Todo:', '', 'Completed:',
                *[f'{index+3} · Feature {index+1}' for index in range(14)]]
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows)
    assert spec.text().splitlines() == expected
    assert progress.label == '17.1 Write tests · 42 out of 45'
    assert rows[-1]['number'] == '17.2'
    assert reader.read(plan) == rows
    assert generate.call_count == 15
    assert plan.read_text() == source
    print(None)
