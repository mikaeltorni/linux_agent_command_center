"""Regress the goal start that bypassed Codex's ordinary prompt hook."""

import json
import time
import threading
from datetime import datetime, timezone

import pytest

import harness_rate_worker
import agent_status_publisher as publisher
import acc_model_status_bar as model
import agent_workflow_status as workflow
from test_workflow_followup_reset import session, write_plan
from test_kitty_outline import _host_with_mock_display
from test_workflow_stage_segments import expected_stage_section
from agent_workflow_status import read_workflow_progress


TURN = '01a129ed-8641-7890-a0fb-8a2761cfe039'
THREAD = '01a1284c-169e-7fb1-8f03-779095a3fa86'


def native_event(kind, instant, turn=TURN):
    """Encode the actual native event shape independently of application output.

    Parameters: kind - native event selector; instant - UTC epoch; turn - native turn id.
    Returns: one complete rollout record.
    """
    print(f'kind={kind} instant={instant} turn={turn}')
    result = json.dumps({'timestamp': datetime.fromtimestamp(instant, timezone.utc).isoformat(),
                         'type': 'event_msg', 'payload': {'type': kind, 'turn_id': turn,
                         'root_turn_id': turn, 'started_at': int(instant),
                         'model_context_window': 258400, 'collaboration_mode_kind': 'default'}}) + '\n'
    print(result)
    return result


def native_fixture(session, tmp_path):
    """Bind one isolated account rollout to its exact registered session.

    Parameters: session - existing public lifecycle fixture; tmp_path - isolated account root.
    Returns: tracker, state, row, plan, other plan, clock, and rollout.
    """
    print(f'session={session} tmp_path={tmp_path}')
    tracker, state, row, plan, second, clock = session
    home = tmp_path / 'account-3'
    path = home / 'sessions/2026/10/11' / f'rollout-{THREAD}.jsonl'
    path.parent.mkdir(parents=True)
    path.write_text(native_event('task_complete', clock['epoch'] - 10, 'old'))
    row.update(kind='codex', runtime_session_id=THREAD, tmux_name='acc-first')
    row['launch_env']['CODEX_HOME'] = str(home)
    state['session_context'] = {str(path): {'session_id': THREAD, 'cwd': str(tmp_path)}}
    write_plan(plan, 'complete', clock['epoch'] - 5)
    write_plan(second, 'complete', clock['epoch'] - 5)
    result = tracker, state, row, plan, second, clock, path
    print(result)
    return result


def test_native_user_start_resets_public_scanner_without_prompt_hook(session, tmp_path):
    """Reproduce an unattributed task_started with no user_message or prompt command.

    Parameters: session - isolated lifecycle; tmp_path - isolated account root.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    tracker, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    original = plan.read_text()
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    tracker.process_session_line(state, path, native_event('task_started', clock['epoch']))
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    assert model.agent_workflow_payload(dict(row, id='second', launch_env={
        'ACC_WORKFLOW_FILE': str(second)}))['label'] == 'Complete'
    assert plan.read_text() == ''
    archives = list(plan.parent.glob('first.*.previous.md'))
    assert len(archives) == 1 and archives[0].read_text() == original
    assert state['agents']['owned']['active_turn_id'] == TURN
    print(None)


def test_native_start_reaches_both_displays_while_status_tick_is_blocked(session, tmp_path, monkeypatch):
    """Observe real appended goal records before the full publisher can finish.

    Parameters: session - isolated lifecycle; tmp_path - isolated state/account;
        monkeypatch - optional work and clock isolation.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} monkeypatch={monkeypatch}')
    _, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    target = tmp_path / model.PAYLOAD_FILENAME
    payload = model.build_model_status_payload(
        [{'kind': 'codex', 'phase': 'DONE', 'tmux_name': 'acc-first',
          'ready_completed_at': datetime.fromtimestamp(clock['epoch']-10, timezone.utc).isoformat()}],
        [row], worktree_for=lambda _: str(tmp_path))
    target.write_text(json.dumps(payload))
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text().splitlines() == [
        'Complete', *expected_stage_section(read_workflow_progress(plan))]
    entered, release = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        """Hold the full tick to expose an independent UI start observer.

        Parameters: args - publisher inputs; kwargs - publisher options.
        Returns: None.
        """
        print(f'args={args} kwargs={kwargs}')
        entered.set()
        release.wait(4)
        print(None)

    monkeypatch.setattr(publisher, 'publish_agent_status_tick', blocked)
    monkeypatch.setattr(publisher, 'default_state_dir', lambda: tmp_path)
    monkeypatch.setattr(publisher.TaskTimeHistory, 'backfill', lambda *args, **kwargs: 0)
    monkeypatch.setattr(harness_rate_worker, 'relay_rates', lambda stop, state: state.update(rows=[]))
    try:
        with publisher.background_status_publisher(lambda: state, lambda: [row]):
            assert entered.wait(1)
            # Let source discovery establish its cursor before appending.
            time.sleep(0.1)
            started = time.perf_counter()
            with path.open('a') as stream:
                stream.write(native_event('task_started', clock['epoch']))
            deadline = started + 0.5
            menu = json.loads(target.read_text())['providers'][0]['agents'][0]
            while time.perf_counter() < deadline and menu['phase'] != 'RUNNING':
                time.sleep(0.01)
                menu = json.loads(target.read_text())['providers'][0]['agents'][0]
            clock['poll'] += 0.01
            host._refresh_workflow()
            assert host.workflow.spec.text() == 'Investigate · Awaiting plan'
            assert menu['workflow']['label'] == host.workflow.spec.text()
            assert menu['phase'] == 'RUNNING'
            assert menu['ready_completed_at'] == ''
            assert not release.is_set()
            assert plan.read_text() == ''
            assert second.read_text() == next(plan.parent.glob('first.*.previous.md')).read_text()
    finally:
        release.set()
    print(None)


@pytest.mark.parametrize('wrong_home', [False, True])
def test_native_observer_does_not_replay_completed_or_other_account_turns(session, tmp_path, wrong_home):
    """Preserve completion on startup and ignore another account's linked copy.

    Parameters: session - isolated lifecycle; tmp_path - account root;
        wrong_home - whether the only available source is outside the owning account.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} wrong_home={wrong_home}')
    _, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    if wrong_home:
        row['launch_env']['CODEX_HOME'] = str(tmp_path / 'account-2')
        with path.open('a') as stream:
            stream.write(native_event('task_started', clock['epoch']))
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    assert workflow.read_workflow_request_time(plan) == 0
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    print(None)


def test_native_observer_handles_partial_duplicate_invalid_and_newer_plan(session, tmp_path):
    """Keep append boundaries, monotonic checkpoints and fresh plans intact.

    Parameters: session - isolated lifecycle; tmp_path - account root.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    _, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    event = native_event('task_started', clock['epoch'])
    with path.open('a') as stream:
        stream.write(event[:40])
    observer.poll()
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    with path.open('a') as stream:
        stream.write(event[40:])
    assert observer.poll() == 1
    checkpoint = workflow.read_workflow_request_time(plan)
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    rejected = [event, native_event('task_started', clock['epoch'] - 2),
                '{bad json}\n', json.dumps({'type': 'event_msg', 'timestamp': 'invalid',
                'payload': {'type': 'task_started', 'turn_id': 'bad'}}) + '\n']
    for record in rejected:
        with path.open('a') as stream:
            stream.write(record)
        assert observer.poll() == 0
        assert workflow.read_workflow_request_time(plan) == checkpoint
        assert model.agent_workflow_payload(row)['label'] == '3.2 Write code · 1 out of 3'
    # Truncation starts a new file epoch; an actual later event remains visible.
    path.write_text(native_event('task_started', clock['epoch'] + 2, 'later'))
    assert observer.poll() == 1
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    print(None)
