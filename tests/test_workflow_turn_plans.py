"""Verify the assigned Markdown file and both progress consumers on idle starts."""

import json
from datetime import datetime, timezone
import os
from pathlib import Path

import pytest

import acc_model_status_bar as model
from agent_workflow_status import NativeWorkflowStarts, read_workflow_progress
from test_workflow_stage_segments import expected_stage_section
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
    assert host.workflow.spec.text().splitlines() == [
        'Complete', *expected_stage_section(read_workflow_progress(plan))]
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
    assert host.workflow.spec.text() == 'Investigate · Awaiting plan'
    assert model.agent_workflow_payload(row)['label'] == host.workflow.spec.text()
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    clock['poll'] += 1
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines() == [
        'Question · 3.2 Write code · 1 out of 3',
        *expected_stage_section(read_workflow_progress(plan))]
    assert model.agent_workflow_payload(row)['label'] == host.workflow.spec.text().splitlines()[0]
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
    assert plan.stat().st_ino == inode
    accepted = plan.read_text()
    assert accepted.startswith(initial)
    assert accepted.count(f'> Follow-up received: {prompt}\n') == 1
    assert not list(plan.parent.glob('first.*.previous.md'))
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines()[0] == same_plan['label']
    if route == 'hook':
        tracker.process_session_line(state, rollout, message)
    else:
        submit_prompt(tracker, goal, prompt)
    assert plan.read_text() == accepted
    updated = accepted.replace('| retained baseline |', '| retained baseline and extra case |')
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


@pytest.mark.parametrize('route', ['scanner', 'observer', 'startup', 'recovery'])
def test_new_native_goal_from_idle_opens_a_plan_but_its_continuation_reuses_it(session, tmp_path, route):
    """Distinguish the launcher's explicit /goal from goal-attributed continuation.

    Parameters: session - isolated tracker; tmp_path - private account;
        route - incremental scanner or observer, or either startup recovery.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} route={route}')
    from test_workflow_goal_continuation import goal_start

    tracker, state, row, plan, _, clock, rollout = native_fixture(session, tmp_path)
    state['agents']['owned']['active_turn'] = False
    epoch = clock['epoch']
    old = plan.read_bytes()
    launch = json.dumps({'timestamp': tracker.now(), 'type': 'event_msg',
        'payload': {'type': 'thread_goal_updated', 'threadId': row['runtime_session_id'],
            'goal': {'threadId': row['runtime_session_id'], 'objective': 'Check the catalog',
                'status': 'active', 'tokensUsed': 0, 'timeUsedSeconds': 0,
                'createdAt': int(epoch), 'updatedAt': int(epoch)}}}) + '\n'
    start = goal_start(epoch + .1, 'new-goal-turn')
    observer = NativeWorkflowStarts(tmp_path)
    if route == 'observer':
        observer.refresh(state, [row])
        observer.poll()
    if route == 'scanner':
        tracker.process_session_line(state, rollout, launch)
        tracker.process_session_line(state, rollout, start)
    else:
        with rollout.open('a') as stream:
            stream.write(launch + start)
        if route == 'recovery':
            tracker.recover_registered_session_turns(state, [rollout])
        else:
            observer.refresh(state, [row])
            observer.poll()
    assert plan.is_file() and plan.read_bytes() == b''
    assert list(plan.parent.glob('first.*.previous.md'))[0].read_bytes() == old
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    written = write_plan(plan, 'in_progress', epoch + 1)
    inode = plan.stat().st_ino
    steering = json.loads(launch)
    steering['timestamp'] = datetime.fromtimestamp(epoch + 2, timezone.utc).isoformat()
    steering['payload']['goal'].update(createdAt=int(epoch + 2), updatedAt=int(epoch + 2))
    message = json.dumps(steering) + '\n'
    if route in {'scanner', 'recovery'}:
        tracker.process_session_line(state, rollout, message)
    else:
        with rollout.open('a') as stream:
            stream.write(message)
        observer.poll()
    assert model.agent_workflow_payload(row)['label'] == 'Updating plan · 3.2 Write code · 1 out of 3'
    assert plan.stat().st_ino == inode
    assert plan.read_text() == written + '\n\n> Follow-up received: Check the catalog\n'
    write_plan(plan, 'in_progress', epoch + 3)
    end = native_event('task_complete', epoch + 5, 'new-goal-turn')
    continued = goal_start(epoch + 6, 'automatic')
    steering['timestamp'] = datetime.fromtimestamp(epoch + 6, timezone.utc).isoformat()
    steering['payload']['goal'].update(tokensUsed=650, timeUsedSeconds=4, updatedAt=int(epoch + 6))
    resume = json.dumps(steering) + '\n'
    if route in {'scanner', 'recovery'}:
        tracker.process_session_line(state, rollout, end)
        tracker.process_session_line(state, rollout, resume)
        tracker.process_session_line(state, rollout, continued)
    else:
        with rollout.open('a') as stream:
            stream.write(end + resume + continued)
        observer.poll()
    assert plan.read_text() == written and plan.stat().st_ino == inode
    assert len(list(plan.parent.glob('first.*.previous.md'))) == 1
    assert model.agent_workflow_payload(row)['label'] == '3.2 Write code · 1 out of 3'
    print(None)


@pytest.fixture
def antigravity_session(session, tmp_path, monkeypatch):
    """Connect the native bridge to the public tracker parser without launching agents.

    Parameters: session - isolated tracker and clock; tmp_path - private home;
        monkeypatch - hook input and process isolation.
    Returns: session, event sender and native history file.
    """
    print(f'session=<isolated> tmp_path={tmp_path} monkeypatch={monkeypatch}')
    from rust_tools import antigravity_sample

    tracker, state, row, plan, other, clock = session
    row['kind'] = 'antigravity'
    state['agents']['owned'].update(kind='antigravity', active_turn=False, active_turn_id='')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('ACC_ANTIGRAVITY_RUN_ID', 'owned')
    monkeypatch.delenv('ACC_ANTIGRAVITY_SESSION_ID', raising=False)
    history = tmp_path / '.gemini/antigravity-cli/history.jsonl'
    history.parent.mkdir(parents=True)

    calls = tmp_path / 'tracker-calls'
    program = tmp_path / '.local/bin/codex-agent-tracker'
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text('#!/bin/sh\nprintf "%s\\0" "$@" "$(printf "\\001")" >> "$HOME/tracker-calls"\n')
    program.chmod(0o755)

    def deliver():
        """Run the recorded tracker commands in the isolated tracker.

        Parameters: none.
        Returns: None.
        """
        print('parameters=none')
        recorded = calls.read_text() if calls.exists() else ''
        calls.unlink(missing_ok=True)
        for command in recorded.split('\x01\0')[:-1]:
            args = tracker.parse_args(command.split('\0')[:-1])
            assert args.func(args) == 0
        print(None)

    def send(event, prompt=None, conversation='12345678-1234-4321-8765-123456789abc', **fields):
        """Write native history before a hook or status sample.

        Parameters: event - hook name or status sample; prompt - optional submission;
            conversation - native conversation ID within this launch; fields - additional native event fields.
        Returns: None.
        """
        print(f'event={event} prompt=<redacted> conversation={conversation} fields=<redacted>')
        clock['epoch'] += 2
        if prompt:
            with history.open('a') as stream:
                stream.write(json.dumps({'conversationId': conversation, 'display': prompt,
                                         'timestamp': int(clock['epoch'] * 1000) - 70}) + '\n')
        hook = event in ('PreInvocation', 'Stop')
        payload = ({'hookEventName': event, 'conversationId': conversation} if hook else
                   {'agent_state': event, 'conversation_id': conversation})
        payload.update(fields)
        antigravity_sample(Path(os.environ['ACC_TRACKER_STATE_DIR']), 'owned', payload, clock['epoch'], hook)
        deliver()
        print(None)

    result = session, send, history
    print("result=<isolated session, sender and history>")
    return result


def test_antigravity_fresh_plan_after_stop(antigravity_session):
    """Archive each completed plan once and preserve automatic invocations.

    Parameters: antigravity_session - native event stream connected to the tracker.
    Returns: None.
    """
    print(f'antigravity_session={antigravity_session}')
    session, send, history = antigravity_session
    tracker, state, row, plan, other, clock = session
    peer = write_plan(other, 'complete', clock['epoch'])
    send('PreInvocation', 'Initial task')
    active = write_plan(plan, 'in_progress', clock['epoch'] + 1)
    send('Stop')
    with history.open('a') as stream:
        stream.write('invalid\nnull\n')
        stream.write(json.dumps({'conversationId': 'other', 'display': 'unrelated',
                                 'timestamp': int(clock['epoch'] * 1000) + 1}) + '\n')
    send('PreInvocation')
    assert plan.read_text() == active
    assert not list(plan.parent.glob('first.*.previous.md'))
    for index in (1, 2, 3):
        completed = write_plan(plan, 'complete', clock['epoch'] + 1)
        inode = plan.stat().st_ino
        send('Stop')
        if index == 1:
            send('PreInvocation', '/goal Start the next task')
        elif index == 2:
            send('working', '/goal Start the next task')
            send('PreInvocation')
        else:
            send("PreInvocation")
        assert plan.read_bytes() == b''
        assert plan.stat().st_ino != inode
        assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
        archives = sorted(plan.parent.glob('first.*.previous.md'))
        assert len(archives) == index
        assert archives[-1].stat().st_ino == inode
        assert archives[-1].read_text() == completed
        assert other.read_text() == peer
    print(None)


def test_antigravity_active_prompts_append_once(antigravity_session):
    """Keep the live turn and record steering even on unchanged status samples.

    Parameters: antigravity_session - native event stream connected to the tracker.
    Returns: None.
    """
    print(f'antigravity_session={antigravity_session}')
    session, send, history = antigravity_session
    tracker, state, row, plan, other, clock = session
    send('PreInvocation', 'Original task')
    agent = state['agents']['owned']
    timer = agent['active_started_at']
    turn = agent['active_turn_id']
    expected = write_plan(plan, 'in_progress', clock['epoch'] + 1)
    inode = plan.stat().st_ino
    for event, prompt in [('working', 'Include the second case'), ('PreInvocation', 'Check the menu'),
                          ('Stop', 'Keep the earlier checks')]:
        send(event, prompt)
        expected += f'\n\n> Follow-up received: {prompt}\n'
        assert plan.read_text() == expected, event
        assert plan.stat().st_ino == inode
        assert agent['active_started_at'] == timer
        if event != 'Stop':
            send(event)
            assert plan.read_text() == expected
            assert agent['active_turn_id'] == turn
            assert model.agent_workflow_payload(row)['label'] == 'Updating plan · 3.2 Write code · 1 out of 3'
    assert not agent['active_turn']
    send('PreInvocation')
    assert plan.read_text() == expected
    assert not list(plan.parent.glob('first.*.previous.md'))
    assert not other.exists()
    journal = next((tracker.STATE_DIR / 'antigravity').glob('*.jsonl'))
    assert 'Include the second case' not in journal.read_text()
    print(None)


def test_antigravity_new_conversation_in_same_window(antigravity_session):
    """Start a clean workflow when the same launch switches conversations.

    Parameters: antigravity_session - native event stream connected to the tracker.
    Returns: None.
    """
    print(f'antigravity_session={antigravity_session}')
    session, send, history = antigravity_session
    tracker, state, row, plan, other, clock = session
    send('PreInvocation', 'Original task')
    completed = write_plan(plan, 'complete', clock['epoch'] + 1)
    send('Stop')
    new_id = 'e42eb9f8-a77a-408f-822b-e92e61066af1'
    send('working', 'Another task', new_id)
    send('PreInvocation', conversation=new_id)
    assert plan.read_bytes() == b''
    archive, = plan.parent.glob('first.*.previous.md')
    assert archive.read_text() == completed
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    print(None)


def test_antigravity_timer_between_native_start_and_publisher_tick(antigravity_session):
    """Time a confirmed follow-up while the snapshot still describes the previous finish.

    Parameters: antigravity_session - isolated native hooks, clock and tracker.
    Returns: None.
    """
    print("antigravity_session=<isolated>")
    session_data, send, _ = antigravity_session
    _, _, row, plan, _, clock = session_data
    row["tmux_name"] = "acc-first"
    old = dict(kind="antigravity", phase="DONE", tmux_name="acc-first",
               phase_reason="completed-footer", run_active=False,
               ready_completed_at=datetime.fromtimestamp(clock["epoch"], timezone.utc).isoformat())
    send("PreInvocation", "Resume work")
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    now = datetime.fromtimestamp(clock["epoch"] + 27, timezone.utc)
    payload = model.build_model_status_payload([old], [row], now=now, worktree_for=lambda _: row["project_path"])
    visible = payload["providers"][0]["agents"][0]
    assert visible["phase"] == "RUNNING"
    assert model.format_agent_phase_label(visible, now=now) == "0:27"
    assert visible["run_active"] is True
    assert old["phase"] == "DONE"
    send("working", "Also check the timer")
    steered = model.build_model_status_payload([visible], [row], now=now, worktree_for=lambda _: row["project_path"])
    assert model.format_agent_phase_label(steered["providers"][0]["agents"][0], now=now) == "0:27"
    send("Stop")
    for previous in (old, visible):
        refreshed = model.build_model_status_payload([previous], [row], now=now, worktree_for=lambda _: row["project_path"])
        finished = refreshed["providers"][0]["agents"][0]
        assert model.format_agent_phase_label(finished, now=now) == "DONE"
        assert not finished["run_active"]
    print(None)


def test_antigravity_automatic_work_keeps_one_start(antigravity_session, monkeypatch, tmp_path):
    """Keep the original start across native pauses and announce real new work.

    Parameters: antigravity_session - isolated native hooks; monkeypatch - speech capture;
        tmp_path - isolated tracker root.
    Returns: None.
    """
    print(f"antigravity_session=<isolated> monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from antigravity_status import read_launch_status
    from agent_status_publisher import build_agent_status_entries

    session_data, send, _ = antigravity_session
    tracker, state, row, plan, _, clock = session_data
    row["tmux_name"] = "acc-current"
    monkeypatch.setenv("ACC_WORKFLOW_FILE", str(plan))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    announcements = []
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda agent: announcements.append(agent["token"]))
    send("PreInvocation")
    agent = state["agents"]["owned"]
    original = agent["active_started_at"]
    active = write_plan(plan, "in_progress", clock["epoch"] + 1)
    for gap in (34, 9):
        turn = agent["active_turn_id"]
        send("Stop")
        send("idle")
        clock["epoch"] += gap - 4
        send("PreInvocation")
        assert announcements == ["owned"], gap
        assert agent["active_turn"] and agent["active_turn_id"] != turn
        assert agent["active_started_at"] == original
        assert read_launch_status(tmp_path, "owned")["started_at"] == original
        entry, = build_agent_status_entries(
            state, [row], state_dir=tmp_path, activity_state={}, rate_limit_status={},
            now=datetime.fromtimestamp(clock["epoch"] + 1, timezone.utc),
            capture_pane=lambda _: "esc to cancel", tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {},
        )
        assert entry.phase == "RUNNING"
        assert entry.run_started_at.isoformat() == original
        stale = dict(kind="antigravity", phase="DONE", tmux_name="acc-current",
                     ready_completed_at=agent["active_completed_at"])
        preview = model.build_model_status_payload([stale], [row], worktree_for=lambda _: row["project_path"])
        assert preview["providers"][0]["agents"][0]["run_started_at"] == original
        assert plan.read_text() == active
    send("Stop")
    send("PreInvocation", "A different task")
    assert announcements == ["owned", "owned"]
    assert agent["active_started_at"] != original
    assert read_launch_status(tmp_path, "owned")["started_at"] == agent["active_started_at"]
    assert plan.read_bytes() == b""
    write_plan(plan, "complete", clock["epoch"] + 1)
    send("Stop")
    send("PreInvocation")
    assert announcements == ["owned"] * 3
    assert plan.read_bytes() == b""
    print(None)


def test_antigravity_background_work_stays_running(antigravity_session, monkeypatch):
    """Keep the live feature visible until the last background job finishes.

    Parameters: antigravity_session - native event stream and tracker; monkeypatch - speech capture.
    Returns: None.
    """
    print(f"antigravity_session=<isolated> monkeypatch={monkeypatch}")
    from agent_status_publisher import build_agent_status_entries
    from agent_workflow_status import read_workflow_request
    from antigravity_status import read_launch_status

    session_data, send, _ = antigravity_session
    tracker, state, row, plan, _, clock = session_data
    row["tmux_name"] = "acc-current"
    monkeypatch.setenv("ACC_WORKFLOW_FILE", str(plan))
    announcements = []
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda agent: announcements.append("start"))
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *args: announcements.append("finish"))
    send("PreInvocation")
    agent = state["agents"]["owned"]
    original = agent["active_started_at"]
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    request = read_workflow_request(plan)
    for gap in (3, 56):
        send("Stop", fullyIdle=False, terminationReason="NO_TOOL_CALL")
        send("idle", context_window={"total_input_tokens": gap, "total_output_tokens": 1})
        clock["epoch"] += gap
        entry, = build_agent_status_entries(
            state, [row], state_dir=tracker.STATE_DIR, activity_state={}, rate_limit_status={},
            now=datetime.fromtimestamp(clock["epoch"], timezone.utc),
            capture_pane=lambda _: "Running command...\nesc to cancel", tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {},
        )
        assert entry.phase == "RUNNING", gap
        assert entry.run_started_at.isoformat() == original
        assert read_launch_status(tracker.STATE_DIR, "owned", include_finish=True)["state"] == "working"
        assert agent["active_turn"] and not plan.with_suffix(".completion.json").exists()
        assert model.agent_workflow_payload(row)["label"] == "3.2 Write code · 1 out of 3"
        send("PreInvocation")
        assert agent["active_turn_id"] == request["turn_id"]
        assert read_workflow_request(plan) == request
        assert announcements == ["start"]
    write_plan(plan, "complete", clock["epoch"] + 1)
    for _ in range(2):
        send("Stop", fullyIdle=True, terminationReason="NO_TOOL_CALL")
    assert not agent["active_turn"]
    assert read_launch_status(tracker.STATE_DIR, "owned", include_finish=True)["started_at"] == original
    assert model.agent_workflow_payload(row)["label"] == "Complete"
    assert announcements == ["start", "finish"]
    print(None)


@pytest.mark.parametrize("fields", [
    {"terminationReason": "USER_CANCELED"},
    {"terminationReason": "ERROR"},
    {"error": "failed"},
])
def test_antigravity_background_interruption(antigravity_session, fields):
    """End a canceled or failed run even with background work outstanding.

    Parameters: antigravity_session - isolated tracker and hooks; fields - interruption signal.
    Returns: None.
    """
    print(f"antigravity_session=<isolated> fields={fields}")
    from antigravity_status import read_launch_status

    session_data, send, _ = antigravity_session
    tracker, state, _, plan, _, clock = session_data
    send("PreInvocation")
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    send("Stop", fullyIdle=False, **fields)
    assert not state["agents"]["owned"]["active_turn"]
    assert read_launch_status(tracker.STATE_DIR, "owned")["state"] == "error"
    assert json.loads(plan.with_suffix(".completion.json").read_text())["outcome"] == "Interrupted"
    print(None)
