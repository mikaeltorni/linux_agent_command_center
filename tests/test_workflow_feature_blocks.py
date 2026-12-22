"""Public checks that every requested feature stays visible; run pytest tests/test_workflow_feature_blocks.py."""

import pytest

from acc_model_status_bar import agent_workflow_payload
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec

TEAL = (55, 211, 190)
DIM_TEAL = (32, 87, 82)


def feature_plan(tmp_path, features, active=None):
    """Save a five-phase plan with one code cycle per feature.

    Parameters: tmp_path - isolated project; features - feature names in plan order;
        active - feature being implemented, or None when everything is complete.
    Returns: the absolute saved plan path.
    """
    print(f'tmp_path={tmp_path} features={features} active={active}')
    phases = ['Investigate', 'Plan', 'Establish worktree', 'Write code', 'Write documentation']
    outer = {phase: 'complete' for phase in phases}
    if active is not None:
        outer.update({'Write code': 'in_progress', 'Write documentation': 'pending'})
    rows = [(phase, '-', '-', f'{phase} action', 'complete') for phase in phases[:3]]
    for index, feature in enumerate(features):
        current = features.index(active) if active is not None else len(features)
        statuses = ['complete'] * 3 if index < current else ['pending'] * 3
        if index == current:
            statuses = ['complete', 'in_progress', 'pending']
        for stage, status in zip(('3.1', '3.2', '3.3'), statuses):
            rows.append(('Write code', feature, stage, f'Change {feature}', status))
    for action in ('Write README', 'Commit README'):
        rows.append(('Write documentation', '-', '-', action, outer['Write documentation']))
    lines = ['# Workflow', '## Tasks', '| Order | Task | Status | Details |', '| --- | --- | --- | --- |']
    lines += [f'| {i} | {phase} | {outer[phase]} | details |' for i, phase in enumerate(phases, 1)]
    lines += ['## Microsteps', '| Step | Phase | Feature | Stage | Action | Status | Evidence |',
              '| --- | --- | --- | --- | --- | --- | --- |']
    lines += [f'| {i} | {" | ".join(row)} | seen |' for i, row in enumerate(rows, 1)]
    path = tmp_path / 'tmp' / 'workflow' / 'features.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n')
    print(path)
    return path


def teal_blocks(spans):
    """Join step sections separated by the small inner gap into feature blocks.

    Parameters: spans - ordered start, end and color entries for teal sections only.
    Returns: list of blocks, each a list of its section colors.
    """
    print(f'spans={spans}')
    blocks, previous = [], None
    for start, end, color in spans:
        if previous is None or start - previous > 2:
            blocks.append([])
        blocks[-1].append(color)
        previous = end
    print(blocks)
    return blocks


@pytest.mark.parametrize('features,active,expected', [
    (['one'], None, [[TEAL] * 3]),
    (['one', 'two'], None, [[TEAL] * 3] * 2),
    (['one', 'two'], 'one', [[TEAL, TEAL, DIM_TEAL], [DIM_TEAL] * 3]),
    (['one', 'two', 'three'], 'two', [[TEAL] * 3, [TEAL, TEAL, DIM_TEAL], [DIM_TEAL] * 3]),
])
def test_terminal_bar_shows_one_teal_block_per_feature(tmp_path, features, active, expected):
    """Draw each requested feature as its own teal block with its own step progress.

    Parameters: tmp_path - isolated project; features - requested features; active - current
        feature or None; expected - section colors for each teal block.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} features={features} active={active} expected={expected}')
    progress = read_workflow_progress(feature_plan(tmp_path, features, active))
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(440)
    teal = [(left, left + width, color) for left, width, color in rectangles if color in (TEAL, DIM_TEAL)]
    assert teal_blocks(teal) == expected
    assert rectangles[-1][0] + rectangles[-1][1] == 440
    print(None)


def test_published_segments_keep_features_separate_on_afk_card(tmp_path):
    """Publish one code segment per feature and draw them apart on the AFK card.

    Parameters: tmp_path - isolated project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    afk = pytest.importorskip('acc_afk_indicator', reason='needs tkinter', exc_type=ImportError)
    path = feature_plan(tmp_path, ['one', 'two'], 'two')
    entry = {'id': 'features', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(path)}}
    segments = agent_workflow_payload(entry)['segments']
    code = [segment for segment in segments if segment['phase'] == 'Write code']
    assert [(segment['feature'], segment['status'], segment['steps']) for segment in code] == [
        ('one', 'complete', {'3.1': 'complete', '3.2': 'complete', '3.3': 'complete'}),
        ('two', 'in_progress', {'3.1': 'complete', '3.2': 'in_progress', '3.3': 'pending'}),
    ]
    bars = afk.workflow_segments({'segments': segments}, 440)
    assert [len(block) for block in teal_blocks(bars[3:9])] == [3, 3]
    print(None)


@pytest.mark.parametrize('names,expected', [
    (['one', 'two'], ['3 · Change one', '4 · Change two', 'Commit README', '… 1 earlier completions']),
    (['one', 'two', 'three'], ['3 · Change one', '4 · Change two', '5 · Change three',
                               '… 2 earlier completions']),
    (['one', 'two', 'three', 'four'], ['4 · Change two', '5 · Change three', '6 · Change four',
                                       '… 3 earlier completions']),
])
def test_completed_list_prefers_features_over_readme_rows(tmp_path, names, expected):
    """List finished features before README actions when the preview is full.

    Parameters: tmp_path - isolated project; names - finished features; expected - Completed rows.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} names={names} expected={expected}')
    progress = read_workflow_progress(feature_plan(tmp_path, names))
    summaries = tuple({'number': f'{index}.2', 'status': 'complete', 'summary': f'Change {name}'}
                      for index, name in enumerate(names, 3))
    lines = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=summaries).text().splitlines()
    assert lines[lines.index('Completed:') + 1:] == expected
    print(None)
