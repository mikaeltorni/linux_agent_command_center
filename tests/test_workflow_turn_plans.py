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


@pytest.mark.parametrize('route,prompt,status', [
    ('hook', 'Cover the extra case', 'in_progress'),
    ('scanner', 'Could this include the extra case?', 'complete'),
    ('observer', 'Cover the extra case', 'in_progress'),
])
def test_active_prompt_keeps_plan_visible_and_refreshes_in_place(session, tmp_path, monkeypatch, route, prompt, status):
    """Show receipt of steering without losing the measured work or its file.

    Parameters: session - isolated tracker; tmp_path - private native account;
        monkeypatch - isolates taskbar publication; route - prompt delivery
        entrypoint; prompt - extra request or question; status - saved plan progress.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} monkeypatch={monkeypatch} route={route} prompt={prompt} status={status}')
    from test_workflow_goal_continuation import goal_start

    tracker, state, row, plan, other, clock, rollout = native_fixture(session, tmp_path)
    monkeypatch.setattr(tracker, 'STATE_DIR', tmp_path)
    epoch = clock['epoch']
    other_bytes = other.read_bytes()
    initial = write_plan(plan, status, epoch - 1)
    inode = plan.stat().st_ino
    goal = 'replayed-goal'
    observer = NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    start = goal_start(epoch, goal)
    if route == 'observer':
        with rollout.open('a') as stream:
            stream.write(start)
        observer.poll()
    else:
        tracker.process_session_line(state, rollout, start)
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    before = model.agent_workflow_payload(row)
    assert before['label'] == ('Complete' if status == 'complete' else '3.2 Write code · 1 out of 3')
    taskbar = tmp_path / model.PAYLOAD_FILENAME
    payload = model.build_model_status_payload(
        [{'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-first'}],
        [row], worktree_for=lambda _: str(tmp_path))
    taskbar.write_text(json.dumps(payload))
    clock['epoch'] = epoch + 35
    message = json.dumps({'timestamp': tracker.now(), 'type': 'response_item', 'payload': {
        'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': prompt}],
        'internal_chat_message_metadata_passthrough': {'turn_id': goal, 'content_item_kinds': ['user.text'],
            'content_item_metadata': [{'provenance': {'type': 'user'}}]}}}) + '\n'
    if route == 'hook':
        submit_prompt(tracker, goal, prompt)
    elif route == 'scanner':
        tracker.process_session_line(state, rollout, message)
    else:
        with rollout.open('a') as stream:
            stream.write(message)
        observer.poll()
    same_plan = model.agent_workflow_payload(row)
    expected = 'Updating plan' if status == 'complete' else 'Updating plan · 3.2 Write code · 1 out of 3'
    assert same_plan['label'] == expected
    assert json.loads(taskbar.read_text())['providers'][0]['agents'][0]['workflow'] == same_plan
    assert same_plan['completed'] == before['completed']
    assert same_plan['total'] == before['total']
    assert plan.stat().st_ino == inode and plan.read_text() == initial
    assert not list(plan.parent.glob('first.*.previous.md'))
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines()[0] == same_plan['label']
    updated = initial.replace('| retained baseline |', '| retained baseline and extra case |')
    plan.write_text(updated)
    host._refresh_workflow()
    after = model.agent_workflow_payload(row)
    assert not after['label'].startswith('Updating plan')
    assert after['completed'] == before['completed']
    assert after['total'] == before['total']
    assert host.workflow.spec.text().splitlines()[0] == after['label']
    model.write_model_status_payload(payload, path=taskbar, registry_rows=[row])
    assert json.loads(taskbar.read_text())['providers'][0]['agents'][0]['workflow'] == after
    assert plan.read_text() == updated and plan.stat().st_ino == inode
    assert other.read_bytes() == other_bytes
    print(None)
