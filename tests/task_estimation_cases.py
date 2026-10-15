"""Shared public-state observations for rejected timing samples."""

import pytest
from agent_task_estimation import TaskTimeHistory
from test_task_time_estimation import progress


def seed_case(state_dir):
    """Publicly establish independently measured timing history for a rejection.

    Parameters: state_dir - isolated test storage.
    Returns: the history store and independently expected public forecast fields.
    """
    print(f'state_dir={state_dir}')
    history = TaskTimeHistory(state_dir)
    for key, seconds, units in (('one', 240, 4), ('two', 960, 8), ('three', 360, 2)):
        history.record_completed(key, seconds=seconds, units=units, project='/project', kind='codex', model='model')
    result = history, {'remaining_seconds': 360, 'sample_count': 3, 'stage_sample_counts': {}}
    print(result)
    return result


def current_observations(expected_state):
    """Construct every affected public forecast observation from fixture expectations.

    Parameters: expected_state - independently known forecast values after public seeding.
    Returns: public estimate arguments and expected affected result fields.
    """
    print(f'expected_state={expected_state}')
    result = ((progress(), {'project': '/project', 'kind': 'codex', 'model': 'model'}, expected_state),)
    print(result)
    return result


def expect_rejection(state_dir, key, seconds, units):
    """Seed history, reject one sample and immediately observe unchanged public values.

    Parameters: state_dir - isolated storage; key - rejected sample id;
        seconds - rejected or valid duration; units - rejected or valid action count.
    Returns: None.
    """
    print(f'state_dir={state_dir} key={key} seconds={seconds} units={units}')
    history, expected = seed_case(state_dir)
    observations = current_observations(expected)
    assert observations
    with pytest.raises(ValueError):
        history.record_completed(key, seconds=seconds, units=units)
    for plan, selectors, fields in observations:
        actual = history.estimate(plan, **selectors)
        assert {field: actual[field] for field in fields} == fields
    print(None)
