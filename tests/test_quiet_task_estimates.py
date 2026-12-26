"""Numeric forecast displays with adaptive diagnostics kept in metadata."""

import pytest
from agent_activity_age import task_estimate_label
from agent_task_estimation import TaskTimeHistory
from test_task_time_estimation import progress


@pytest.mark.parametrize('status,label,expected', [
    ('estimated', '~9m left', '~9m left'),
    ('estimated', '  ~1h   5m left · recalibrating ', '~1h 5m left'),
    ('overrun', '~2h left · recalibrating · low confidence', '~2h left'),
    ('learning', 'learning time estimates', ''),
    ('estimated', 'past estimate', ''),
    ('estimated', '', ''), ('estimated', 'unavailable', ''),
    ('complete', '~9m left', ''), ('unavailable', '~9m left', ''),
    ('estimated', 123, ''), ([], '~9m left', ''),
])
def test_shared_forecast_display_accepts_numeric_labels_only(status, label, expected):
    """Normalize duration labels and omit absent, malformed or diagnostic forecasts.

    Parameters: status - published estimate state; label - published display label; expected - required visible text.
    Returns: None.
    """
    print(f'status={status} label={label} expected={expected}')
    assert task_estimate_label({'task_time_estimate': {'status': status, 'label': label}}) == expected
    print(None)


def test_sparse_history_is_silent_without_changing_learning_status(tmp_path):
    """Preserve cold-start learning metadata without a visible status message.

    Parameters: tmp_path - isolated history store.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    result = TaskTimeHistory(tmp_path).estimate(progress())
    assert result['status'] == 'learning'
    assert result['sample_count'] == 0
    assert result['remaining_seconds'] is None
    assert result['label'] == ''
    print(None)
