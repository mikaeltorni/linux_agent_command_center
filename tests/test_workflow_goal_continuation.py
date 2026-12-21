"""Reproduce the November 7 session's automatic-goal progress reset."""

import json
from datetime import datetime, timezone

import pytest

import acc_model_status_bar as model
import agent_workflow_status as workflow
from test_kitty_outline import _host_with_mock_display
from test_native_workflow_start import native_event, native_fixture
from test_workflow_followup_reset import session, write_plan
from test_workflow_stage_segments import expected_stage_section
from agent_workflow_status import read_workflow_progress


@pytest.fixture(autouse=True)
def offline_summaries(monkeypatch):
    """Keep optional display summaries offline during lifecycle regression checks.

    Parameters: monkeypatch - test-local dependency override.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    monkeypatch.setattr('workflow_code_summaries.summarize_code_action', lambda *args, **kwargs: '')
    print(None)


def goal_start(instant, turn):
    """Encode the reported native goal continuation with its real attribution.

    Parameters: instant - event epoch; turn - new native turn identifier.
    Returns: newline-terminated native record.
    """
    print(f'instant={instant} turn={turn}')
    item = json.loads(native_event('task_started', instant, turn))
    item['payload']['turn_attribution'] = {
        'turn_id': turn, 'turn_trigger': 'goal', 'parent_turn_id': 'old',
        'root_turn_id': 'old', 'initiating_agent_path': None}
    result = json.dumps(item) + '\n'
    print(result)
    return result


@pytest.mark.parametrize('source', ['scanner', 'observer', 'recovery', 'scanner-recovery'])
def test_goal_continuations_preserve_plan_and_both_displays(session, tmp_path, source):
    """Retain measured work through repeated goal turns and finish normally.

    Parameters: session - isolated public tracker; tmp_path - private account;
        source - real scanner, independent observer, or either restart recovery path.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} source={source}')
    tracker, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    workflow.record_workflow_request(plan, clock['epoch'])
    original = write_plan(plan, 'in_progress', clock['epoch'] + 1)
    other = second.read_bytes()
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    expected = '3.2 Write code · 1 out of 3'
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    for offset in (2, 4):
        workflow.record_workflow_completion(plan, clock['epoch'] + offset - 0.5, 'Complete')
        turn = f'goal-{offset}'
        event = goal_start(clock['epoch'] + offset, turn)
        if source == 'scanner':
            tracker.process_session_line(state, path, event)
            assert state['agents']['owned']['active_turn_id'] == turn
        else:
            with path.open('a') as stream:
                stream.write(event)
            if source in {'recovery', 'scanner-recovery'}:
                # Scanner context survives a monitor restart even if the start
                # has scrolled outside the independent observer's bounded tail.
                if source == 'scanner-recovery':
                    state['session_context'][str(path)].pop('lifecycle_binding_version', None)
                    tracker.recover_registered_session_turns(state, [path])
                    assert state['session_context'][str(path)]['workflow_continuation'] is True
                else:
                    state['session_context'][str(path)].update(
                        turn_id=turn, task_started_at=json.loads(event)['timestamp'],
                        workflow_continuation=True)
                with path.open('a') as stream:
                    stream.write(json.dumps({'payload': {'text': 'x' * 270000}}) + '\n')
                observer = workflow.NativeWorkflowStarts(tmp_path)
                observer.refresh(state, [row])
            observer.poll()
        host._refresh_workflow()
        assert model.agent_workflow_payload(row)['label'] == expected
        assert host.workflow.spec.text().splitlines() == [
            expected, *expected_stage_section(read_workflow_progress(plan))]
        snapshot = model.build_model_status_payload(
            [{'kind': 'codex', 'phase': 'DONE', 'tmux_name': row['tmux_name'],
              'ready_completed_at': datetime.fromtimestamp(clock['epoch'] + offset - 0.5,
                                                          timezone.utc).isoformat()}],
            [row], worktree_for=lambda _: str(tmp_path))
        visible = snapshot['providers'][0]['agents'][0]
        assert visible['phase'] == 'RUNNING'
        assert visible['ready_completed_at'] == ''
        assert visible['workflow']['label'] == expected
        assert workflow.read_workflow_request_time(plan) == int((clock['epoch'] + offset) * 1_000_000_000)
        assert plan.read_text() == original
        assert second.read_bytes() == other
    # Late completion from a prior goal turn cannot finish the current one.
    assert workflow.record_workflow_completion(plan, clock['epoch'] + 3, 'Complete') is False
    assert model.agent_workflow_payload(row)['label'] == expected
    write_plan(plan, 'complete', clock['epoch'] + 4.5)
    workflow.record_workflow_completion(plan, clock['epoch'] + 5, 'Complete')
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    # A genuine new user task still requires a fresh plan.
    tracker.process_session_line(state, path, native_event('task_started', clock['epoch'] + 6, 'user-next'))
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    assert model.agent_workflow_payload(dict(row, id='second', launch_env={
        'ACC_WORKFLOW_FILE': str(second)}))['label'] == 'Complete'
    assert plan.read_text() == ''
    archives = list(plan.parent.glob('first.*.previous.md'))
    assert len(archives) == 1 and 'retained baseline' in archives[0].read_text()
    print(None)


@pytest.mark.parametrize('attribution', [None, {}, 'goal', {'turn_trigger': 'user'},
                                      {'turn_trigger': 'goal'}, {'turn_trigger': 'unknown'}])
def test_attribution_controls_plan_reset_through_native_scanner(session, tmp_path, attribution):
    """Require explicit goal attribution and retain legacy user-start behavior.

    Parameters: session - isolated tracker; tmp_path - isolated account;
        attribution - absent, malformed or explicit native turn attribution.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} attribution={attribution}')
    tracker, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    original = write_plan(plan, 'in_progress', clock['epoch'] - 1)
    event = json.loads(native_event('task_started', clock['epoch']))
    event['payload']['turn_attribution'] = attribution
    tracker.process_session_line(state, path, json.dumps(event))
    expected = ('3.2 Write code · 1 out of 3' if attribution == {'turn_trigger': 'goal'}
                else 'Investigate · Awaiting plan')
    assert model.agent_workflow_payload(row)['label'] == expected
    if attribution == {'turn_trigger': 'goal'}:
        assert plan.read_text() == original
    else:
        assert plan.read_text() == ''
        archives = list(plan.parent.glob('first.*.previous.md'))
        assert len(archives) == 1 and archives[0].read_text() == original
    print(None)


@pytest.mark.parametrize('metadata', [None, {'requested_at_ns': 1},
    {'requested_at_ns': 1, 'plan_requested_at_ns': True},
    {'requested_at_ns': 1, 'plan_requested_at_ns': -1},
    {'requested_at_ns': 1, 'plan_requested_at_ns': 2}])
def test_checkpoint_upgrade_and_malformed_metadata(session, metadata):
    """Handle legacy or invalid metadata without changing plans or borrowing state.

    Parameters: session - isolated registered workflow; metadata - old or malformed checkpoint.
    Returns: None.
    """
    print(f'session={session} metadata={metadata}')
    _, _, row, plan, _, clock = session
    original = write_plan(plan, 'in_progress', clock['epoch'] - 1)
    if metadata is not None:
        plan.with_suffix('.request.json').write_text(json.dumps(metadata))
    assert workflow.record_workflow_request(plan, clock['epoch'], continuation=True)
    assert model.agent_workflow_payload(row)['label'] == '3.2 Write code · 1 out of 3'
    assert not workflow.record_workflow_request(plan, clock['epoch'] - 2, continuation=True)
    assert plan.read_text() == original
    print(None)


def test_goal_continuation_cannot_make_an_unupdated_user_plan_current(session, tmp_path):
    """Preserve a genuine user request's freshness requirement across goal turns.

    Parameters: session - isolated registered workflow; tmp_path - isolated native account.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    tracker, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    tracker.process_session_line(state, path, native_event('task_started', clock['epoch']))
    tracker.process_session_line(state, path, goal_start(clock['epoch'] + 2, 'goal-next'))
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    assert model.agent_workflow_payload(row)['label'] == '3.2 Write code · 1 out of 3'
    print(None)


@pytest.mark.parametrize('source', ['scanner', 'observer', 'recovery'])
@pytest.mark.parametrize('goal', [True, False])
def test_native_steering_keeps_visible_workflow_progress(session, tmp_path, source, goal):
    """Replay the folder-picker update within an already-started native turn.

    Parameters: session - isolated public tracker; tmp_path - private account;
        source - scanner, independent observer, or startup recovery; goal - goal-triggered turn.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} source={source} goal={goal}')
    tracker, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    epoch = clock['epoch']
    turn = '01a1f3ec-25bd-7bc1-810a-a0550ea6ec36'
    start = goal_start(epoch, turn) if goal else native_event('task_started', epoch, turn)
    update = json.dumps({
        'timestamp': datetime.fromtimestamp(epoch + 245, timezone.utc).isoformat(),
        'type': 'response_item',
        'payload': {'type': 'message', 'role': 'user', 'content': [
            {'type': 'input_text', 'text': 'it just freezes there not showing any folders anymore'}],
            'internal_chat_message_metadata_passthrough': {'turn_id': turn,
                'content_item_kinds': ['user.text'],
                'content_item_metadata': [{'provenance': {'type': 'user'}}]}}}) + '\n'
    original = write_plan(plan, 'in_progress', epoch + 37)
    other = second.read_bytes()
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    if source == 'scanner':
        tracker.process_session_line(state, path, start)
        tracker.process_session_line(state, path, update)
    else:
        with path.open('a') as stream:
            stream.write(start + update)
        if source == 'recovery':
            tracker.recover_registered_session_turns(state, [path])
        else:
            observer.poll()

    expected = 'Updating plan · 3.2 Write code · 1 out of 3'
    assert model.agent_workflow_payload(row)['label'] == expected
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines() == [
        expected, *expected_stage_section(read_workflow_progress(plan))]
    assert plan.read_text() == original + '\n\n> Follow-up received: it just freezes there not showing any folders anymore\n'
    assert second.read_bytes() == other
    assert workflow.read_workflow_request_time(plan) == int((epoch + 245) * 1_000_000_000)
    assert workflow.read_workflow_request(plan)['plan_requested_at_ns'] == (0 if goal else int(epoch * 1_000_000_000))

    tracker.process_session_line(state, path, native_event('task_started', epoch + 300, 'next-task'))
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    print(None)
