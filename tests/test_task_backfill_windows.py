"""Public regressions for task-local historical timing on resumed conversations."""

import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent_task_estimation import TaskTimeHistory
from agent_workflow_status import record_workflow_request
from task_estimation_cases import expect_rejection
from test_task_time_estimation import NOW, progress, registry


def requested_row(tmp_path, name='resumed'):
    """Create a completed private plan submitted an hour after conversation creation.

    Parameters: tmp_path - independent project storage; name - private session id.
    Returns: registered task metadata with a trustworthy current submission checkpoint.
    """
    print(f'tmp_path={tmp_path} name={name}')
    row = registry(tmp_path, name)
    assert record_workflow_request(row['launch_env']['ACC_WORKFLOW_FILE'], (NOW+timedelta(hours=1)).timestamp())
    print(row)
    return row


def test_backfill_counts_current_task_without_borrowing_earlier_conversation_work(tmp_path):
    """Learn 120 seconds per current task rather than 720 including an older task.

    Parameters: tmp_path - isolated registry and timing database.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path / 'state')
    intervals = [(NOW, NOW+timedelta(seconds=600)),
                 (NOW+timedelta(hours=1), NOW+timedelta(hours=1,seconds=120))]
    for index in range(3):
        row = requested_row(tmp_path, f'resumed-{index}')
        assert history.backfill([row], interval_reader=MagicMock(return_value=intervals)) == 1
    result = history.estimate(progress(), kind='codex', model='model')
    assert result['sample_count'] == 3
    assert result['remaining_seconds'] == 180  # 120/2 actions * 3 remaining actions
    print(None)


@pytest.mark.parametrize('start_seconds,end_seconds', [(0, 600), (0, 3600), (3600, 3600), (7200, 7260), (7260, 7320)])
def test_prior_confirmed_turn_cannot_train_an_unconfirmed_current_task(tmp_path, start_seconds, end_seconds):
    """Skip old evidence and immediately preserve independently seeded forecast values.

    Parameters: tmp_path - isolated completed plan and history; start_seconds - native interval start;
        end_seconds - native interval end outside or exactly on the accepted task window.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} start_seconds={start_seconds} end_seconds={end_seconds}')
    row = requested_row(tmp_path)
    reader = MagicMock(return_value=[(NOW+timedelta(seconds=start_seconds), NOW+timedelta(seconds=end_seconds))])
    expect_rejection(tmp_path / 'state', lambda history: history.backfill([row], interval_reader=reader),
                     expected_error=None, rejected_result=0)
    print(None)


def test_earlier_model_effort_cannot_disqualify_current_task_dimensions(tmp_path):
    """Select current model/effort contexts within the current task window.

    Parameters: tmp_path - isolated native transcript and completed plans.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path / 'state')
    for index in range(3):
        row = requested_row(tmp_path, f'dimensions-{index}')
        row['runtime_session_id'] = f'current-{index}'
        home = tmp_path / f'codex-{index}'
        row['launch_env']['CODEX_HOME'] = str(home)
        path = home / f'sessions/rollout-current-{index}.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text('\n'.join(json.dumps(record) for record in (
            {'type': 'turn_context', 'timestamp': NOW.isoformat(), 'payload': {'model': 'old', 'effort': 'high'}},
            {'type': 'turn_context', 'timestamp': (NOW+timedelta(hours=1)).isoformat(), 'payload': {'model': 'current', 'effort': 'low'}},
        )))
        assert history.backfill([row], interval_reader=MagicMock(return_value=[
            (NOW+timedelta(hours=1), NOW+timedelta(hours=1,seconds=120))])) == 1
    result = history.estimate(progress(), kind='codex', model='current', effort='low')
    assert result['sample_count'] == 3
    assert result['remaining_seconds'] == 180
    print(None)


def test_crossing_interval_counts_only_after_request_and_preserves_existing_samples(tmp_path):
    """Clip intervals at the task checkpoint and retain deduplicated completed history.

    Parameters: tmp_path - independent plans and history.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    history = TaskTimeHistory(tmp_path / 'state')
    for index in range(3):
        row = requested_row(tmp_path, f'crossing-{index}')
        reader = MagicMock(return_value=[(NOW+timedelta(minutes=59,seconds=40), NOW+timedelta(hours=1,seconds=40))])
        assert history.backfill([row], interval_reader=reader) == 1
        assert history.backfill([row], interval_reader=reader) == 0
    result = history.estimate(progress(), kind='codex', model='model')
    assert result['remaining_seconds'] == 60  # 40 seconds / 2 * 3
    assert result['sample_count'] == 3
    print(None)


def test_measured_seconds_clips_unsorted_evidence():
    """Merge overlapping intervals without losing subsecond boundaries.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from agent_task_estimation import measured_seconds

    cutoff = NOW + timedelta(seconds=5)
    intervals = [(NOW + timedelta(microseconds=a), NOW + timedelta(microseconds=b))
                 for a, b in [(4000001, 6000000), (500000, 2000000), (-1, 1000000), (5, 2)]]
    assert measured_seconds(iter(intervals), NOW, cutoff) == pytest.approx(2.999999, abs=1e-10)
    assert measured_seconds([], NOW, cutoff) == 0
    print(None)
