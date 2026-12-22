"""Public checks for consolidated equal-width workflow stage segments."""

from pathlib import Path

import pytest

from agent_workflow_status import (
    WorkflowMicrostep,
    WorkflowProgress,
    read_workflow_progress,
)
from workflow_stage_segments import workflow_stage_segments
from acc_model_status_bar import agent_workflow_payload
from kitty_outline_helper import WorkflowProgressSpec


STAGE_COPY = {
    'Investigate': 'Inspect code and logs; reproduce the issue',
    'Plan': 'Choose the change, scope and verification checks',
    'Establish worktree': 'Create an isolated task checkout',
    'Write code': '✓ Tests · ✓ Implementation · ✓ Commit',
    'Write documentation': 'Update, verify and commit the README',
}
STAGE_MARKERS = {
    'complete': '✓',
    'in_progress': '▶',
    'pending': '○',
    'skipped': '⊘',
}


def expected_stage_section(progress):
    """Build the expanded panel's stage block from independent expected copy.

    Parameters: progress - measured workflow progress.
    Returns: blank separator, Stages heading, and one labeled line per stage.
    """
    print(f'progress=<{len(progress.microsteps)} actions>')
    lines = ['', 'Stages:']
    for stage in workflow_stage_segments(progress):
        description = STAGE_COPY[stage.phase]
        if stage.phase == 'Write code':
            labels = []
            for key, name in [('3.1', 'Tests'), ('3.2', 'Implementation'), ('3.3', 'Commit')]:
                statuses = {row.status for row in progress.microsteps if row.stage == key}
                if statuses:
                    symbol = next(mark for status, mark in [('in_progress', '▶'), ('pending', '○'),
                                                            ('complete', '✓'), ('skipped', '⊘')]
                                  if status in statuses)
                    labels.append(f'{symbol} {name}')
            description = ' · '.join(labels) or 'Write tests, implement and commit each feature'
        marker = STAGE_MARKERS[stage.status]
        lines.append(f'{marker} {stage.label} · {description}')
    print(lines)
    return lines


def multi_repo_plan(tmp_path, skipped_stage=False):
    """Save a two-repository plan with repeated setup and feature cycles.

    Parameters: tmp_path - isolated project root; skipped_stage - omit later
        code stages as explicitly skipped.
    Returns: the absolute session-plan path.
    """
    print(f'tmp_path={tmp_path} skipped_stage={skipped_stage}')
    code_status = 'skipped' if skipped_stage else 'complete'
    source = '''# Workflow
## Goal
Repair both repositories consistently
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Investigate | complete | inspected both repositories |
| 2 | Plan | complete | scoped both fixes |
| 3 | Establish worktree | complete | isolated both checkouts |
| 4 | Write code | complete | delivered both features |
| 5 | Write documentation | complete | updated the README |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Investigate | - | - | Inspect first repository | complete | logs read |
| 2 | Plan | - | - | Scope first repository | complete | checks chosen |
| 3 | Establish worktree | - | - | Isolate first repository | complete | checkout linked |
| 4 | Write code | first/repo | 3.1 | Exercise first feature | complete | observed |
| 5 | Write code | first/repo | 3.2 | Implement first feature | complete | observed |
| 6 | Write code | first/repo | 3.3 | Commit first feature | complete | observed |
| 7 | Write code | second/repo | 3.1 | Exercise second feature | complete | observed |
| 8 | Write code | second/repo | 3.2 | Implement second feature | complete | observed |
| 9 | Write code | second/repo | 3.3 | Commit second feature | complete | observed |
| 10 | Investigate | - | - | Inspect second repository | complete | logs read |
| 11 | Plan | - | - | Scope second repository | complete | checks chosen |
| 12 | Establish worktree | - | - | Isolate second repository | complete | checkout linked |
| 13 | Write code | second/repo | 3.1 | Exercise a later feature | complete | observed |
| 14 | Write code | second/repo | 3.2 | Defer code work | {code_status} | recorded |
| 15 | Write code | second/repo | 3.3 | Defer commit work | {code_status} | recorded |
| 16 | Write code | second/repo | 3.1 | Exercise another feature | complete | observed |
| 17 | Write code | second/repo | 3.2 | Implement another feature | complete | observed |
| 18 | Write code | second/repo | 3.3 | Commit another feature | complete | observed |
| 19 | Write documentation | - | - | Verify both READMEs | complete | checked |
| 20 | Write documentation | - | - | Commit both READMEs | complete | delivered |
'''.format(code_status=code_status)
    path = tmp_path / 'tmp' / 'workflow' / 'stages.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    print(path)
    return path


def test_consolidated_stages_are_equal_width_and_deduplicated(tmp_path):
    """Collapse duplicate setup phases and repeated coding stages into five stages with one bar per feature.

    Parameters: tmp_path - isolated project root.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = multi_repo_plan(tmp_path)
    progress = read_workflow_progress(path)
    stages = workflow_stage_segments(progress)
    assert [(stage.phase, stage.stage, stage.label) for stage in stages] == [
        ('Investigate', '', 'Investigate'),
        ('Plan', '', 'Plan'),
        ('Establish worktree', '', 'Establish worktree'),
        ('Write code', '', 'Write code'),
        ('Write documentation', '', 'Write documentation'),
    ]
    assert [stage.status for stage in stages] == ['complete'] * 5
    assert [(stage.completed, stage.total) for stage in stages] == [
        (2, 2), (2, 2), (2, 2), (12, 12), (2, 2),
    ]
    assert {stage.label: stage.description for stage in stages} == STAGE_COPY
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(700)
    assert len(rectangles) == 10
    assert [color for _, _, color in rectangles] == [
        (151, 196, 111), (92, 168, 255), (174, 129, 255),
        *[(55, 211, 190)] * 6, (238, 171, 87),
    ]
    widths = [width for _, width, _ in rectangles]
    assert widths == [110, 111, 111, 35, 36, 36, 35, 36, 36, 111]
    assert sum(widths[3:6]) + 4 == sum(widths[6:9]) + 4 == 111
    assert [rectangles[i + 1][0] - rectangles[i][0] - rectangles[i][1] for i in range(9)] == [
        7, 7, 7, 2, 2, 7, 2, 2, 7,
    ]
    assert rectangles[-1][0] + rectangles[-1][1] == 700
    print(None)


def test_payload_publishes_stage_copy_and_skipped_coding_stage(tmp_path):
    """Publish one labelled segment per consolidated stage including skipped stages.

    Parameters: tmp_path - isolated project root.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = multi_repo_plan(tmp_path, skipped_stage=True)
    progress = read_workflow_progress(path)
    stages = workflow_stage_segments(progress)
    assert [(stage.stage, stage.status, stage.completed, stage.total) for stage in stages] == [
        ('', 'complete', 2, 2), ('', 'complete', 2, 2), ('', 'complete', 2, 2),
        ('', 'complete', 10, 10),
        ('', 'complete', 2, 2),
    ]
    entry = {'id': 'stages', 'project_path': str(tmp_path),
             'launch_env': {'ACC_WORKFLOW_FILE': str(path)}}
    segments = agent_workflow_payload(entry)['segments']
    assert segments == [
        {'phase': 'Investigate', 'status': 'complete', 'label': 'Investigate',
         'description': STAGE_COPY['Investigate']},
        {'phase': 'Plan', 'status': 'complete', 'label': 'Plan',
         'description': STAGE_COPY['Plan']},
        {'phase': 'Establish worktree', 'status': 'complete', 'label': 'Establish worktree',
         'description': STAGE_COPY['Establish worktree']},
        *({'phase': 'Write code', 'status': 'complete', 'label': 'Write code',
           'description': STAGE_COPY['Write code'], 'feature': feature,
           'steps': {'3.1': 'complete', '3.2': 'complete', '3.3': 'complete'}}
          for feature in ('first/repo', 'second/repo')),
        {'phase': 'Write documentation', 'status': 'complete', 'label': 'Write documentation',
         'description': STAGE_COPY['Write documentation']},
    ]
    import acc_afk_indicator as afk
    from workflow_stage_segments import workflow_payload_stage_lines
    bars = afk.workflow_segments({'segments': segments}, 673)
    assert len(bars) == 10
    assert (bars[3][0], bars[8][1]) == pytest.approx((340, 559.667), abs=0.01)
    assert [end - start for start, end, _ in bars[3:9]] == pytest.approx([34.1] * 6, abs=0.5)
    assert [bars[i + 1][0] - bars[i][1] for i in range(3, 8)] == pytest.approx([2, 2, 7, 2, 2])
    lines = workflow_payload_stage_lines(segments, 113)
    assert len(lines) == 6
    assert lines[3] == lines[4] == '✓ Write code · ✓ Tests · ✓ Implementation · ✓ Commit'
    all_skipped_path = tmp_path / 'tmp' / 'workflow' / 'skipped.md'
    all_skipped_path.write_text('''# Workflow
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Plan | complete | scoped |
| 2 | Establish worktree | complete | isolated |
| 3 | Write code | complete | skipped |
| 4 | Write documentation | complete | documented |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | first/repo | 3.1 | Exercise first feature | complete | observed |
| 2 | Write code | first/repo | 3.2 | Skip code work | skipped | user chose no edit |
| 3 | Write code | first/repo | 3.3 | Skip commit work | skipped | no change |
| 4 | Write documentation | - | - | Verify README | complete | checked |
''')
    skipped = read_workflow_progress(all_skipped_path)
    skipped_stages = workflow_stage_segments(skipped)
    assert [(stage.label, stage.status) for stage in skipped_stages] == [
        ('Plan', 'complete'), ('Establish worktree', 'complete'),
        ('Write code', 'complete'),
        ('Write documentation', 'complete'),
    ]
    skipped_rectangles = WorkflowProgressSpec(skipped.tasks, skipped.microsteps).rectangles(280)
    assert len(skipped_rectangles) == 6
    assert [r[2] for r in skipped_rectangles[3:5]] == [(32, 87, 82)] * 2
    assert skipped_rectangles[2][2] == (55, 211, 190)
    assert skipped_stages[2].description == '✓ Tests · ⊘ Implementation · ⊘ Commit'
    print(None)


def test_legacy_actions_condense_into_one_code_stage(tmp_path):
    """Keep legacy phase order while rendering all Write code actions as one bar.

    Parameters: tmp_path - isolated project root.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    path = tmp_path / 'tmp' / 'workflow' / 'legacy.md'
    path.parent.mkdir(parents=True)
    path.write_text('''# Workflow
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Plan | complete | scoped |
| 2 | Establish worktree | complete | isolated |
| 3 | Write code | in_progress | editing |
| 4 | Write documentation | pending | README |
## Microsteps
| Step | Phase | Action | Status | Evidence |
| --- | --- | --- | --- | --- |
| 1 | Write code | Edit parser | complete | saved |
| 2 | Write code | Test quoted \\| input | complete | passed |
| 3 | Write code | Integrate consumer | in_progress | editing |
| 4 | Write code | Deliver installer | pending | later |
| 5 | Write code | Unselected helper | skipped | unavailable |
''')
    progress = read_workflow_progress(path)
    stages = workflow_stage_segments(progress)
    assert [(stage.phase, stage.label, stage.status, stage.completed, stage.total)
            for stage in stages] == [
        ('Plan', 'Plan', 'complete', 0, 0),
        ('Establish worktree', 'Establish worktree', 'complete', 0, 0),
        ('Write code', 'Write code', 'in_progress', 2, 4),
        ('Write documentation', 'Write documentation', 'pending', 0, 0),
    ]
    rectangles = WorkflowProgressSpec(progress.tasks, progress.microsteps).rectangles(280)
    assert len(rectangles) == 4
    assert [color for _, _, color in rectangles] == [
        (92, 168, 255), (174, 129, 255), (55, 211, 190), (96, 73, 46),
    ]
    print(None)


def test_unreported_turn_keeps_complete_stage_and_marks_missing_stage_skipped():
    """Preserve a reported complete code stage when its outer phase lacked an end report.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    progress = WorkflowProgress(
        tasks=(('Write code', 'skipped'), ('Write documentation', 'skipped')),
        microsteps=(
            WorkflowMicrostep(1, 'Write code', 'Write tests', 'complete', 'passed', 'parser', '3.1'),
            WorkflowMicrostep(2, 'Write code', 'Implement parser', 'skipped', 'unreported', 'parser', '3.2'),
        ),
        unreported=('Write code', 'Write documentation'),
        skip_reason='Turn ended before these stages were reported complete',
    )
    stages = workflow_stage_segments(progress)
    assert [(stage.stage, stage.status) for stage in stages] == [
        ('', 'complete'), ('', 'skipped'),
    ]
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, unreported=progress.unreported)
    assert spec.rectangles(207) == (
        (0, 49, (55, 211, 190)), (51, 49, (32, 87, 82)), (107, 100, (96, 73, 46)),
    )
    assert '✓ Tests · ⊘ Implementation' in spec.text()
    print(None)


def test_extended_hover_lists_each_stage_description(tmp_path, monkeypatch):
    """Paint the consolidated stage copy in the expanded workflow panel.

    Parameters: tmp_path - isolated project root; monkeypatch - X11 paint
        substitutes for the hover host.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    from unittest.mock import MagicMock
    import kitty_outline_helper as helper
    path = multi_repo_plan(tmp_path)
    progress = read_workflow_progress(path)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    text = spec.text()
    flattened = ' '.join(text.split())
    assert text.splitlines().count('✓ Write code · ✓ Tests · ✓ Implementation · ✓ Commit') == 1
    assert 'Stages:' in text.splitlines()
    for label, description in STAGE_COPY.items():
        assert f'{label} · {description}' in flattened
    assert spec.text(details=False) == progress.label
    display = MagicMock()
    display.text_extents.side_effect = lambda line: (len(line) * 8, 14, 11)
    banner = helper.TerminalBannerHost(display, 'hover')
    banner.spec = spec
    banner.win = 10
    banner._ensure_window = MagicMock(return_value=True)
    banner._paint = MagicMock()
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 700, 4, None, None, now=1)
    painted = banner._paint.call_args.args[0]
    assert painted == text
    assert spec.text() != progress.label
    print(None)


def test_installers_deploy_stage_segment_module():
    """Include the shared stage segment module in both tracker installations.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    root = Path(__file__).resolve().parents[1]
    tracker = (root / 'lib' / 'codex_agent_tracker.sh').read_text()
    standalone = (root / 'scripts' / 'install_standalone.sh').read_text()
    assert '"$scripts_source/workflow_stage_segments.py" "$bin_dir/workflow_stage_segments.py"' in tracker
    assert '"$SCRIPT_DIR/scripts/workflow_stage_segments.py" "$bin_dir/workflow_stage_segments.py"' in standalone
    print(None)
