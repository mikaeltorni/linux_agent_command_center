"""Documentation features keep the documentation phase and its colour."""

import json

import pytest

from acc_afk_format import workflow_segments
from agent_workflow_status import archive_agent_plans, read_workflow_progress
from kitty_outline_helper import workflow_description_lines
from workflow_stage_segments import (
    PHASE_HEX, workflow_payload_stages, workflow_progress_blocks, workflow_stage_payload,
    workflow_stage_segments,
)


def _plan(rows, code='skipped', docs='in_progress'):
    """Build one saved plan around the given microsteps.

    Parameters: rows - phase, feature, stage, action and status tuples; code - outer
        Write code status; docs - outer Write documentation status.
    Returns: Markdown plan text.
    """
    print(f'rows={rows} code={code} docs={docs}')
    tasks = [('Investigate', 'complete'), ('Plan', 'complete'), ('Establish worktree', 'complete'),
             ('Write code', code), ('Write documentation', docs)]
    lines = ['## Tasks', '| Order | Task | Status | Details |', '| --- | --- | --- | --- |']
    lines += [f'| {i} | {name} | {status} | - |' for i, (name, status) in enumerate(tasks, 1)]
    lines += ['', '## Microsteps', '| Step | Phase | Feature | Stage | Action | Status | Evidence |',
              '| --- | --- | --- | --- | --- | --- | --- |']
    lines += [f'| {i} | {phase} | {feature} | {stage} | {action} | {status} | - |'
              for i, (phase, feature, stage, action, status) in enumerate(rows, 1)]
    result = '\n'.join(lines) + '\n'
    print(result)
    return result


def _cycle(feature, statuses, phase='Write documentation'):
    """Build one feature's four numbered rows.

    Parameters: feature - Feature key; statuses - four row statuses; phase - outer phase.
    Returns: rows accepted by _plan.
    """
    print(f'feature={feature} statuses={statuses} phase={phase}')
    result = [(phase, feature, f'3.{i}', f'{name} {feature}', status) for i, (name, status) in
              enumerate(zip(('Inspect', 'Rewrite', 'Verify', 'Commit'), statuses), 1)]
    print(result)
    return result


DONE = ('complete',) * 4
WAITING = ('pending',) * 4
RUNNING = ('complete', 'in_progress', 'pending', 'pending')


@pytest.fixture
def delegated(tmp_path):
    """Save a documentation request whose subagents keep their own plans.

    Parameters: tmp_path - isolated plan directory.
    Returns: the parent plan path.
    """
    print(f'tmp_path={tmp_path}')
    plan = tmp_path / 'plan.md'
    plan.write_text(_plan(_cycle('a/readme', WAITING) + _cycle('b/readme', WAITING)
                          + _cycle('c/readme', WAITING), docs='pending'))
    agents = plan.with_suffix('.agents')
    agents.mkdir()
    (agents / 'a.md').write_text(_plan(_cycle('a/readme', DONE), docs='complete'))
    (agents / 'b.md').write_text(_plan(_cycle('b/readme', RUNNING)))
    print(plan)
    return plan


def test_delegated_documentation_is_drawn_in_the_documentation_colour(delegated):
    """Give each documentation feature its own yellow block, live from subagent plans.

    Parameters: delegated - parent plan with subagent plans.
    Returns: None.
    """
    print(f'delegated={delegated}')
    progress = read_workflow_progress(delegated)
    assert progress.stage == 'Write documentation'
    assert progress.phase_counts('Write documentation') == (5, 12)
    assert progress.label == '7.2 Write documentation · Rewrite b/readme · 5 out of 12'
    blocks = [b for b in workflow_progress_blocks(progress) if b.phase == 'Write documentation']
    assert {b.feature: b.status for b in blocks} == {
        'a/readme': 'complete', 'b/readme': 'in_progress', 'c/readme': 'pending'}
    assert all(len(b.steps) == 4 for b in blocks)
    code = [b for b in workflow_progress_blocks(progress) if b.phase == 'Write code']
    assert [(b.status, b.steps) for b in code] == [('skipped', ())]
    payload = json.loads(json.dumps([workflow_stage_payload(b) for b in workflow_progress_blocks(progress)]))
    assert [b.steps for b in workflow_payload_stages(payload) if b.phase == 'Write documentation'] == [
        b.steps for b in blocks]
    colors = [color for *_, color in workflow_segments({'segments': payload}, 600)]
    assert colors.count(PHASE_HEX['Write documentation']) >= 5
    assert PHASE_HEX['Write code'] not in colors
    print(None)


def test_documentation_panel_lists_features_once(delegated):
    """Describe each documentation feature by its writing action, not all four rows.

    Parameters: delegated - parent plan with subagent plans.
    Returns: None.
    """
    print(f'delegated={delegated}')
    progress = read_workflow_progress(delegated)
    lines = workflow_description_lines(progress, ())
    text = '\n'.join(lines)
    assert 'Rewrite c/readme' in text.partition('Completed')[0]
    assert 'Rewrite a/readme' in text.partition('Completed')[2]
    assert 'Inspect' not in text and 'Commit' not in text
    segment = next(s for s in workflow_stage_segments(progress) if s.phase == 'Write documentation')
    assert 'Writing' in segment.description and 'Tests' not in segment.description
    print(None)


def test_code_and_final_readme_rows_keep_their_phases(tmp_path):
    """Keep code teal and the plain README rows in one documentation block.

    Parameters: tmp_path - isolated plan directory.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    plan = tmp_path / 'plan.md'
    plain = [('Write documentation', '-', '-', 'Write and verify README.md', 'pending'),
             ('Write documentation', '-', '-', 'Commit documentation', 'pending')]
    code = _cycle('a/export', RUNNING, 'Write code') + _cycle('a/import', WAITING, 'Write code')
    plan.write_text(_plan(code + plain, code='in_progress', docs='pending'))
    progress = read_workflow_progress(plan)
    assert progress.label.startswith('4.2 Write code')
    assert [(b.phase, b.feature) for b in workflow_progress_blocks(progress)][3:] == [
        ('Write code', 'a/export'), ('Write code', 'a/import'), ('Write documentation', '')]
    plan.write_text(_plan(code + _cycle('a/guide', WAITING) + plain, code='in_progress', docs='pending'))
    blocks = workflow_progress_blocks(read_workflow_progress(plan))[3:]
    assert [(b.phase, b.feature, b.total) for b in blocks] == [
        ('Write code', 'a/export', 4), ('Write code', 'a/import', 4),
        ('Write documentation', 'a/guide', 4), ('Write documentation', '', 2)]
    print(None)


def test_parent_code_rows_yield_to_subagent_documentation(tmp_path):
    """Replace a parent's mislabelled rows when the subagent reports documentation.

    Parameters: tmp_path - isolated plan directory.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    plan = tmp_path / 'plan.md'
    plan.write_text(_plan(_cycle('a/readme', WAITING, 'Write code'), docs='pending'))
    plan.with_suffix('.agents').mkdir()
    (plan.with_suffix('.agents') / 'a.md').write_text(_plan(_cycle('a/readme', RUNNING)))
    progress = read_workflow_progress(plan)
    assert {s.phase for s in progress.microsteps} == {'Write documentation'}
    assert dict(progress.tasks)['Write documentation'] == 'in_progress'
    assert dict(progress.tasks)['Write code'] == 'skipped'
    print(None)


def test_unfinished_documentation_plan_is_not_archived(delegated):
    """Keep a running documentation subagent's plan where it writes it.

    Parameters: delegated - parent plan with subagent plans.
    Returns: None.
    """
    print(f'delegated={delegated}')
    archive = delegated.with_name('plan.1.previous.md')
    archive_agent_plans(delegated, archive)
    assert [p.name for p in delegated.with_suffix('.agents').iterdir()] == ['b.md']
    assert [p.name for p in archive.with_suffix('.agents').iterdir()] == ['a.md']
    print(None)


@pytest.mark.parametrize('feature,stage', [('-', '3.1'), ('a/readme', '3.1 Inspect'), ('a/readme', 'draft')])
def test_malformed_documentation_cycles_are_ignored(tmp_path, feature, stage):
    """Reject the same malformed cycle cells that code rows reject.

    Parameters: tmp_path - isolated plan directory; feature - Feature cell; stage - Stage cell.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} feature={feature} stage={stage}')
    plan = tmp_path / 'plan.md'
    plan.write_text(_plan([('Write documentation', feature, stage, 'Rewrite', 'pending')]))
    assert read_workflow_progress(plan).microsteps == ()
    print(None)
