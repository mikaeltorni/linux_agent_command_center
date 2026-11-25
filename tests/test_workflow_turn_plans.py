"""Verify the assigned Markdown file and both progress consumers on idle starts."""

import json
from datetime import datetime, timezone

import pytest

import acc_model_status_bar as model
from agent_workflow_status import NativeWorkflowStarts
from test_kitty_outline import _host_with_mock_display
from test_native_workflow_start import native_event, native_fixture
from test_workflow_followup_reset import session, submit_prompt, write_plan


@pytest.mark.parametrize('route', ['hook', 'scanner', 'observer'])
def test_idle_question_opens_fresh_plan_in_both_displays(session, tmp_path, route):
    """Start a new plan while idle even when the prompt is phrased as a question.

    Parameters: session - isolated tracker; tmp_path - private native account;
        route - accepted prompt entrypoint.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} route={route}')
    tracker, state, row, plan, other, clock, rollout = native_fixture(session, tmp_path)
    state['agents']['owned']['active_turn'] = False
    old = plan.read_bytes()
    other_bytes = other.read_bytes()
    original_inode = plan.stat().st_ino
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text() == 'Complete'
    turn = 'idle-follow-up'
    prompt = 'Which components should we build next?'
    start = native_event('task_started', clock['epoch'], turn)
    message = json.dumps({'timestamp': datetime.fromtimestamp(clock['epoch'] + .1, timezone.utc).isoformat(),
        'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
        'content': [{'type': 'input_text', 'text': prompt}],
        'internal_chat_message_metadata_passthrough': {'turn_id': turn, 'content_item_kinds': ['user.text'],
            'content_item_metadata': [{'provenance': {'type': 'user'}}]}}}) + '\n'
    if route == 'hook':
        submit_prompt(tracker, turn, prompt)
    elif route == 'scanner':
        tracker.process_session_line(state, rollout, start)
        tracker.process_session_line(state, rollout, message)
    else:
        observer = NativeWorkflowStarts(tmp_path)
        observer.refresh(state, [row])
        observer.poll()
        with rollout.open('a') as stream:
            stream.write(start + message)
        observer.poll()
    assert plan.is_file() and plan.stat().st_ino != original_inode
    assert plan.read_bytes() == b''
    archives = list(plan.parent.glob('first.*.previous.md'))
    assert len(archives) == 1 and archives[0].read_bytes() == old
    assert other.read_bytes() == other_bytes
    clock['poll'] += 1
    host._refresh_workflow()
    assert host.workflow.spec.text() == 'Establish worktree · Awaiting plan'
    assert model.agent_workflow_payload(row)['label'] == host.workflow.spec.text()
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    clock['poll'] += 1
    host._refresh_workflow()
    assert '3.2 Write code · 1 out of 3' in host.workflow.spec.text()
    assert model.agent_workflow_payload(row)['label'] == host.workflow.spec.text()
    assert archives[0].read_bytes() == old
    print(None)
