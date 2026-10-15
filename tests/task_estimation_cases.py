"""Shared public-state observations for rejected timing samples."""

import pytest
from agent_task_estimation import TaskTimeHistory
from test_task_time_estimation import progress


def seed_case(state_dir):
    """Publicly establish independently measured timing history for a rejection.

    Parameters: state_dir - isolated test storage.
    Returns: the history store and independent value/count expectations for default, high and low cohorts.
    """
    print(f'state_dir={state_dir}')
    history = TaskTimeHistory(state_dir)
    for key, seconds, units in (('one', 240, 4), ('two', 960, 8), ('three', 360, 2)):
        assert history.record_completed(key, seconds=seconds, units=units, project='/project', kind='codex', model='model')
    expected = {'': {'remaining_seconds': 360, 'estimated_active_seconds': 480, 'sample_count': 3, 'stage_sample_counts': {}},
                'high': {'remaining_seconds': None, 'estimated_active_seconds': None, 'sample_count': 0, 'stage_sample_counts': {}},
                'low': {'remaining_seconds': None, 'estimated_active_seconds': None, 'sample_count': 0, 'stage_sample_counts': {}}}
    result = history, expected
    print(result)
    return result


def current_observations(expected_state):
    """Construct every affected public forecast observation from fixture expectations.

    Parameters: expected_state - independently known cohort forecasts after public seeding.
    Returns: public estimate arguments and expected affected result fields.
    """
    print(f'expected_state={expected_state}')
    result = tuple((progress(), {'kind': 'codex', 'model': 'model', 'effort': effort}, fields)
                   for effort, fields in expected_state.items())
    print(result)
    return result


def expect_rejection(state_dir, operation, expected_error=ValueError, rejected_result=None):
    """Seed history, reject one operation and immediately observe unchanged public values.

    Parameters: state_dir - isolated storage; operation - rejected public call on the seeded history;
        expected_error - required exception class, or None for a rejected no-op;
        rejected_result - required no-op result when no exception is expected.
    Returns: None.
    """
    print(f"state_dir={state_dir} operation={operation} expected_error={expected_error} rejected_result={rejected_result}")
    history, expected = seed_case(state_dir)
    observations = current_observations(expected)
    assert observations
    if expected_error is None:
        assert operation(history) == rejected_result
    else:
        with pytest.raises(expected_error):
            operation(history)
    for plan, selectors, fields in observations:
        actual = history.estimate(plan, **selectors)
        assert {field: actual[field] for field in fields} == fields
    print(None)
