"""Public plan reader checks. Run: uv run --extra test pytest tests/test_workflow_progress.py."""

import pytest
from agent_workflow_status import read_workflow_progress, read_workflow_tasks, read_workflow_stage
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_stage_segments import expected_stage_section

PHASES = '''## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Plan | complete | scope |
| 2 | Establish worktree | complete | isolated |
| 3 | Write code | in_progress | editing |
| 4 | Write documentation | pending | README |
'''
MICRO = '''## Microsteps
| Step | Phase | Action | Status | Evidence |
| --- | --- | --- | --- | --- |
| 1 | Write code | Edit parser | complete | saved |
| 2 | Write code | Test quoted \\| input | complete | passed |
| 3 | Write code | Integrate consumer | in_progress | editing |
| 4 | Write code | Deliver installer | pending | later |
| 5 | Write code | Unselected helper | skipped | unavailable |
| 6 | Write documentation | Describe interface | pending | later |
'''


def plan(tmp_path, content=PHASES + MICRO):
    p = tmp_path / 'tmp/workflow/session.md'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return p


def test_current_phase_counts_and_caption(tmp_path):
    """Preserve measured progress while displaying explicit skipped actions.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(plan(tmp_path))
    assert progress.stage == 'Write code'
    assert progress.phase_counts('Write code') == (2, 4)
    assert progress.label == 'Write code 2 out of 4'
    assert progress.microsteps[1].action == 'Test quoted | input'
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    assert spec.text().splitlines() == [
        'Write code 2 out of 4', 'Skipped: Unselected helper',
        *expected_stage_section(progress)]
    print(None)


def test_legacy_plan_retains_phase_without_invented_counts(tmp_path):
    p = plan(tmp_path, PHASES)
    assert read_workflow_stage(p) == 'Write code'
    assert len(read_workflow_tasks(p)) == 4
    assert read_workflow_progress(p).label == 'Write code'
    assert read_workflow_progress(p).phase_counts('Write code') == (0, 0)


@pytest.mark.parametrize('source', ['', 'relative/path.md', 'relative-project'])
def test_relative_or_empty_source_hides_progress(source):
    assert read_workflow_progress(source).tasks == ()
    assert read_workflow_progress(source).label == ''


@pytest.mark.parametrize('content', ['', 'missing tables', 'x' * 64001])
def test_empty_malformed_or_oversized_plan_hides_progress(tmp_path, content):
    assert read_workflow_progress(plan(tmp_path, content)).label == ''


def test_missing_and_non_utf8_plan_hides_progress(tmp_path):
    assert read_workflow_progress(tmp_path / 'missing.md').tasks == ()
    p = plan(tmp_path)
    p.write_bytes(b'\xff')
    assert read_workflow_progress(p).tasks == ()


def test_invalid_microstep_rows_do_not_corrupt_phase_table(tmp_path):
    bad = '''## Microsteps
| word | Write code | Bad number | complete | evidence |
| 0 | Write code | Nonpositive | complete | evidence |
| 1 | Unknown phase | Wrong phase | complete | evidence |
| 2 | Write code | Unknown status | done | evidence |
| 3 | Write code | Missing column | complete |
| 4 | Write code | Valid | complete | evidence |
| 4 | Write code | Duplicate | pending | evidence |
| 5 | Write code | Next | pending | evidence |
## Feature ledger
| 6 | Write code | Not a step | complete | hash |
'''
    progress = read_workflow_progress(plan(tmp_path, PHASES + bad))
    assert progress.phase_counts('Write code') == (1, 2)
    assert [step.action for step in progress.microsteps] == ['Valid', 'Next']


def test_session_files_and_live_edits_stay_independent(tmp_path):
    first = plan(tmp_path)
    second = first.with_name('other.md')
    second.write_text(PHASES + MICRO.replace('| complete | saved |', '| pending | later |'))
    for _ in range(2):
        assert read_workflow_progress(first).label == 'Write code 2 out of 4'
        assert read_workflow_progress(second).label == 'Write code 1 out of 4'
    first.write_text(PHASES + MICRO.replace('| 3 | Write code | Integrate consumer | in_progress | editing |', '| 3 | Write code | Integrate consumer | complete | tested |'))
    assert read_workflow_progress(first).label == 'Write code 3 out of 4'
    assert read_workflow_progress(second).label == 'Write code 1 out of 4'


def test_all_complete_and_all_skipped_phases(tmp_path):
    assert read_workflow_progress(plan(tmp_path, PHASES.replace('in_progress', 'complete').replace('pending', 'complete'))).label == 'Complete'
    assert read_workflow_progress(plan(tmp_path, PHASES.replace('complete', 'skipped').replace('in_progress', 'skipped').replace('pending', 'skipped'))).label == ''


@pytest.mark.parametrize('token', ['²', '9' * 5000])
def test_invalid_step_conversion_is_ignored(tmp_path, token):
    content = PHASES + '## Microsteps\n| ' + token + ' | Write code | Bad step | complete | evidence |\n'
    assert read_workflow_progress(plan(tmp_path, content)).microsteps == ()


def test_caption_is_painted_below_the_bar(monkeypatch):
    from unittest.mock import MagicMock
    import kitty_outline_helper as helper
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'n1', align='right', y_offset=42)
    banner.spec = WorkflowProgressSpec((('Write code', 'in_progress'),))
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=1)
    display.paint_progress.assert_called_once()
    first = xft.XftDrawStringUtf8.call_args_list[0].args
    assert first[4] == helper.BANNER_PAD_Y + 11 + helper.WORKFLOW_TEXT_OFFSET
    assert first[5] == b'Write code'
    assert len(xft.XftDrawStringUtf8.call_args_list) > 1
    assert display.place.call_args.args[1] + display.place.call_args.args[3] == 896


def test_code_microsteps_expand_between_phase_boundaries(tmp_path):
    """Collapse measured code actions into one equal phase block.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(plan(tmp_path))
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    rects = spec.rectangles(280)
    assert len(rects) == 4  # plan, worktree, consolidated code phase, docs
    assert [r[2] for r in rects] == [
        (92, 168, 255), (174, 129, 255), (55, 211, 190), (96, 73, 46),
    ]
    gaps = [rects[i + 1][0] - rects[i][0] - rects[i][1] for i in range(3)]
    assert gaps == [7, 7, 7]
    assert rects[-1][0] + rects[-1][1] == 280
    assert all(r[1] > 0 for r in rects)
    assert spec.text().splitlines() == [
        'Write code 2 out of 4', 'Skipped: Unselected helper',
        *expected_stage_section(progress)]
    print(None)


def test_segments_resize_safely_with_many_actions(tmp_path):
    rows = ''.join(f'| {i} | Write code | Edit target {i} | pending | later |\n' for i in range(1, 101))
    p = plan(tmp_path, PHASES + '## Microsteps\n' + rows)
    progress = read_workflow_progress(p)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    for width in (1, 20, 120, 280):
        rects = spec.rectangles(width)
        assert all(left >= 0 and size > 0 and left + size <= width for left, size, _ in rects)
        assert all(rects[i][0] + rects[i][1] <= rects[i + 1][0] for i in range(len(rects) - 1))
    assert len(spec.rectangles(280)) == 4


def test_microstep_changes_refresh_bar_even_when_caption_is_unchanged(tmp_path, monkeypatch):
    """Refresh changed segments while retaining the same measured caption.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper
    from test_kitty_outline import _host_with_mock_display
    p = plan(tmp_path)
    host, _ = _host_with_mock_display()
    monkeypatch.setattr(helper.time, 'monotonic', lambda: 10)
    host.set_workflow_project(str(p))
    host._refresh_workflow()
    before = host.workflow.spec.rectangles(280)
    p.write_text((PHASES + MICRO).replace('| in_progress | editing |', '| pending | waiting |'))
    monkeypatch.setattr(helper.time, 'monotonic', lambda: 11)
    host._refresh_workflow()
    changed = read_workflow_progress(p)
    assert host.workflow.spec.text().splitlines() == [
        'Write code 2 out of 4', 'Skipped: Unselected helper',
        *expected_stage_section(changed)]
    assert host.workflow.spec.rectangles(280) != before
    print(None)


STALE_TASKS = '''## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Establish worktree | complete | WT ready |
| 2 | Plan | in_progress | stale outer row |
| 3 | Write code | pending | stale outer row |
| 4 | Write documentation | pending | stale outer row |
'''
STALE_MICRO = '''## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | f | 3.1 | Baseline tests | complete | passed |
| 2 | Write code | f | 3.2 | Implement | complete | passed |
| 3 | Write code | f | 3.3 | Commit | complete | abc1234 |
| 4 | Write documentation | - | - | README | complete | done |
| 5 | Write documentation | - | - | Docs commit | complete | def5678 |
'''


def test_stale_task_rows_reconcile_to_complete_from_microsteps(tmp_path):
    """A plan whose microsteps all finished reports Complete, not a stale Plan row.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    progress = read_workflow_progress(plan(tmp_path, STALE_TASKS + STALE_MICRO))
    assert progress.stage == 'Complete'
    assert progress.label == 'Complete'
    assert progress.counts == (7, 7)
    assert all(status == 'complete' for _, status in progress.tasks)
    print(None)


def test_stale_plan_row_advances_to_running_code_microstep(tmp_path):
    """An in-progress code microstep moves the stage past a stale Plan row.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    content = (STALE_TASKS + STALE_MICRO).replace(
        '| 1 | Write code | f | 3.1 | Baseline tests | complete | passed |',
        '| 1 | Write code | f | 3.1 | Baseline tests | in_progress | running |')
    progress = read_workflow_progress(plan(tmp_path, content))
    assert progress.stage == 'Write code'
    assert progress.label == '3.1 Write tests · 2 out of 3'
    print(None)


def test_plan_without_started_microsteps_stays_in_plan(tmp_path):
    """A fresh plan whose microsteps are all pending still shows the Plan phase.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    content = (STALE_TASKS + STALE_MICRO).replace('| complete |', '| pending |')
    progress = read_workflow_progress(plan(tmp_path, content))
    assert progress.stage == 'Plan'
    assert progress.label == '2 Plan'
    print(None)


def test_saved_plan_wins_over_newer_request_checkpoint(tmp_path):
    """A plan with saved tasks is shown even when the request checkpoint is newer.

    Regression: the awaiting label must not hide a saved plan just because the
    request file is newer than the plan's mtime (mid-work turn boundaries).

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    import os
    import time
    from agent_workflow_status import record_workflow_request
    print(f'tmp_path={tmp_path}')
    p = plan(tmp_path)
    submitted = time.time() + 60
    assert record_workflow_request(p, submitted)
    os.utime(p, (submitted - 10, submitted - 10))
    progress = read_workflow_progress(p)
    assert progress.tasks
    assert progress.stage == 'Write code'
    assert progress.label == 'Write code 2 out of 4'
    print(None)


def test_empty_plan_with_request_checkpoint_still_awaits(tmp_path):
    """Without saved tasks the display still waits for the agent's plan.

    Parameters: tmp_path - isolated workflow project.
    Returns: None.
    """
    import time
    from agent_workflow_status import record_workflow_request
    print(f'tmp_path={tmp_path}')
    p = plan(tmp_path, '')
    assert record_workflow_request(p, time.time() + 60)
    progress = read_workflow_progress(p)
    assert progress.awaiting_update is True
    assert progress.label == 'Investigate · Awaiting plan'
    print(None)
