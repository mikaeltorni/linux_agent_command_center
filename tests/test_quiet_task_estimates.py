"""Numeric forecast displays with adaptive diagnostics kept in metadata."""

import pytest
from agent_activity_age import task_estimate_label
from agent_task_estimation import TaskTimeHistory
from kitty_outline_helper import WorkflowProgressSpec
from test_task_time_estimation import progress
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section
from agent_workflow_status import read_workflow_progress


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


@pytest.mark.parametrize('label,expected', [('~6m left · recalibrating', '~6m left'),
                                           ('learning time estimates', ''), ('past estimate', '')])
def test_workflow_caption_and_feature_rows_omit_legacy_chatter(tmp_path, label, expected):
    """Apply the shared numeric-display policy to the whole caption and active feature.

    Parameters: tmp_path - independent plan; label - published legacy label; expected - numeric suffix or none.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} label={label} expected={expected}')
    plan = read_workflow_progress(cycle_plan(tmp_path, stage='3.1'))
    suffix = f' · {expected}' if expected else ''
    spec = WorkflowProgressSpec(plan.tasks, plan.microsteps, estimate_label=label,
             code_summaries=({'number': '3.2', 'status': 'pending', 'summary': 'Improve estimates'},),
             feature_estimates={'parser': {'status': 'estimated', 'label': label}})
    assert spec.text().splitlines() == [
        plan.label + suffix, '3 · Improve estimates' + suffix,
        *expected_stage_section(plan)]
    print(None)


@pytest.mark.parametrize('label,expected', [('~6m left · recalibrating', '2:05 · ~6m left'),
                                           ('learning time estimates', '2:05'), ('past estimate', '2:05')])
def test_received_legacy_timer_protocol_is_quiet(label, expected):
    """Hide diagnostic text from old protocol senders while retaining their running clock.

    Parameters: label - legacy sender label; expected - required rendered timer and optional estimate.
    Returns: None.
    """
    print(f'label={label} expected={expected}')
    from agent_activity_age import ActivityAgeBanner
    from kitty_outline import build_frame_age_line
    from kitty_outline_helper import OutlineHelperApp
    from test_timer_estimates import NOW
    sender = ActivityAgeBanner(since=1791374400, running=True, estimate_label=label)
    app = object.__new__(OutlineHelperApp)
    app.frames, app._ages = {}, {}
    app._handle_age(build_frame_age_line('note', sender).split())
    assert app._ages['note'].text(NOW.timestamp()) == expected
    print(None)
