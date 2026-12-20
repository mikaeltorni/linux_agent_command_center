"""Public display regressions for completed turns that never report workflow."""

import argparse
import json
import os
import textwrap

import pytest

import acc_model_status_bar as model
import agent_workflow_status as workflow
from workflow_stage_segments import STAGE_DESCRIPTIONS, WRITE_CODE_DESCRIPTION
from test_kitty_outline import _host_with_mock_display
from test_native_workflow_start import native_event, native_fixture
from test_workflow_followup_reset import session, submit_prompt, write_plan
from test_workflow_stage_segments import expected_stage_section


@pytest.fixture(autouse=True)
def offline_summaries(monkeypatch):
    """Prevent optional description generation from reaching external services.

    Parameters: monkeypatch - test-local dependency override.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    monkeypatch.setattr('workflow_code_summaries.summarize_code_action', lambda *args, **kwargs: '')
    print(None)


@pytest.mark.parametrize('plan_kind', ['missing', 'invalid', 'stale'])
def test_completed_question_reports_unreported_stages(session, tmp_path, plan_kind):
    """End a question without allowing stale setup to remain active in either display.

    Parameters: session - isolated public lifecycle; tmp_path - account/project root;
        plan_kind - unavailable current plan form.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} plan_kind={plan_kind}')
    tracker, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    if plan_kind == 'missing':
        plan.unlink()
    elif plan_kind == 'invalid':
        plan.write_text('A response without workflow tables.')
        os.utime(plan, (clock['epoch'] - 1, clock['epoch'] - 1))
    original = plan.read_bytes() if plan.exists() else None
    other = second.read_bytes()
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    with path.open('a') as stream:
        stream.write(native_event('task_started', clock['epoch']))
    assert observer.poll() == 1
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    with path.open('a') as stream:
        stream.write(native_event('task_complete', clock['epoch'] + 2))
    observer.poll()
    progress = model.agent_workflow_payload(row)
    assert progress['label'] == 'Complete'
    assert progress['skipped_text'] == ('Skipped (not reported): Investigate, Plan, Establish worktree, Write code, '
                                       'Write documentation · Turn ended without an updated workflow plan')
    assert progress['segments'] == [
        {'phase': name, 'status': 'skipped', 'label': name,
         'description': STAGE_DESCRIPTIONS.get(name, WRITE_CODE_DESCRIPTION)}
        for name in workflow.PHASE_NAMES
    ]
    assert progress['completed'] == progress['total'] == 0
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    text_lines = host.workflow.spec.text().splitlines()
    skip_lines = textwrap.wrap(progress['skipped_text'], width=64)
    stage_lines = expected_stage_section(host.workflow.spec.progress)
    assert text_lines == [progress['label'], *skip_lines, *stage_lines]
    assert all(len(line) <= 64 for line in text_lines)
    assert host.workflow.spec.rectangles(100, now=0) == host.workflow.spec.rectangles(100, now=1)
    snapshot = model.build_model_status_payload(
        [{'kind': 'codex', 'phase': 'DONE', 'tmux_name': 'acc-first',
          'ready_completed_at': '2026-06-10T12:00:02+00:00'}],
        [row], worktree_for=lambda _: str(tmp_path))
    assert snapshot['providers'][0]['agents'][0]['workflow']['skipped_text'] == progress['skipped_text']
    assert plan.read_bytes() == b''
    archived = [p.read_bytes() for p in plan.parent.glob('first.*.previous.md')]
    assert archived == ([] if original is None else [original])
    assert second.read_bytes() == other
    # A repeated completion must not disturb this display; a new start must reset it.
    with path.open('a') as stream:
        stream.write(native_event('task_complete', clock['epoch'] + 2))
    observer.poll()
    assert model.agent_workflow_payload(row) == progress
    with path.open('a') as stream:
        stream.write(native_event('task_started', clock['epoch'] + 3, 'next'))
    observer.poll()
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    assert not model.agent_workflow_payload(row).get('skipped_text')
    print(None)


@pytest.mark.parametrize('kind', ['claude', 'grok', 'codex'])
def test_public_end_hook_reports_skips_and_rejects_stale_end(session, kind):
    """Observe completion for hook harnesses without allowing a stale hook to end new work.

    Parameters: session - isolated lifecycle; kind - harness using the shared public end hook.
    Returns: None.
    """
    print(f'session={session} kind={kind}')
    tracker, state, row, plan, second, clock = session
    state['agents']['owned']['kind'] = kind
    write_plan(plan, 'complete', clock['epoch'] - 10)
    write_plan(second, 'complete', clock['epoch'] - 10)
    assert submit_prompt(tracker, 'question', 'Implement a new behavior') == 0
    clock['epoch'] += 2
    assert tracker.cmd_turn_complete(argparse.Namespace(token='owned', queue_id='', turn_id='question', status=0)) == 0
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert 'Skipped (not reported)' in host.workflow.spec.text()
    clock['epoch'] += 1
    assert submit_prompt(tracker, 'next', 'Implement a change') == 0
    assert tracker.cmd_turn_complete(argparse.Namespace(token='owned', queue_id='', turn_id='question', status=0)) == 0
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    assert model.agent_workflow_payload(dict(row, id='second', launch_env={'ACC_WORKFLOW_FILE': str(second)}))['label'] == 'Complete'
    print(None)


def test_explicit_skips_are_named_in_top_right(session):
    """Keep measured progress and identify stages the harness explicitly skipped.

    Parameters: session - independent project and display clock.
    Returns: None.
    """
    print(f'session={session}')
    _, _, row, plan, _, clock = session
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    plan.write_text(plan.read_text().replace('| Establish worktree | complete |', '| Establish worktree | skipped |')
                    .replace('| Write documentation | pending |', '| Write documentation | skipped |')
                    .replace('| 3.1 | Check public behavior | complete |', '| 3.1 | Check public behavior | skipped |'))
    progress = model.agent_workflow_payload(row)
    assert progress['label'].startswith('3.2 Write code')
    assert progress['skipped_text'] == 'Skipped: Establish worktree, Write documentation, 3.1 Write tests'
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    text_lines = host.workflow.spec.text().splitlines()
    skip_lines = textwrap.wrap(progress['skipped_text'], width=64)
    stage_lines = expected_stage_section(host.workflow.spec.progress)
    assert text_lines == [progress['label'], *skip_lines, *stage_lines]
    print(None)


def test_finished_partial_plan_never_fabricates_completion(session, tmp_path):
    """Name unfinished reported phases separately while preserving successful measured steps.

    Parameters: session - lifecycle state; tmp_path - isolated native account.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    _, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    with path.open('a') as stream:
        stream.write(native_event('task_started', clock['epoch']))
    observer.poll()
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    original = plan.read_bytes()
    with path.open('a') as stream:
        stream.write(native_event('task_complete', clock['epoch'] + 2))
    observer.poll()
    progress = model.agent_workflow_payload(row)
    assert progress['label'] == 'Task pending · 3.2 Write code · 1 out of 3'
    assert 'skipped_text' not in progress
    assert progress['completed'] == 3 and progress['total'] == 6
    assert progress['task_complete'] is False
    assert plan.read_bytes() == original
    print(None)


def test_observer_abort_stale_end_and_restart_recovery(session, tmp_path):
    """Recover a missed completion and reject unrelated native end records.

    Parameters: session - lifecycle state; tmp_path - independent account and workflow.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    _, state, row, plan, second, clock, path = native_fixture(session, tmp_path)
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    with path.open('a') as stream:
        stream.write(native_event('task_started', clock['epoch']))
    observer.poll()
    before = model.agent_workflow_payload(row)
    for record in [native_event('task_complete', clock['epoch'] - 1, 'old'), '{bad json}\n',
                   native_event('task_complete', clock['epoch'] + 1, 'unrelated')]:
        with path.open('a') as stream:
            stream.write(record)
        observer.poll()
        assert model.agent_workflow_payload(row) == before
        assert model.agent_workflow_payload(dict(row, id='second', launch_env={'ACC_WORKFLOW_FILE': str(second)}))['label'] == 'Complete'
    with path.open('a') as stream:
        stream.write(native_event('turn_aborted', clock['epoch'] + 2))
    # Recover the end from the rollout even when the monitor was restarted.
    restarted = workflow.NativeWorkflowStarts(tmp_path)
    restarted.refresh(state, [row])
    restarted.poll()
    assert model.agent_workflow_payload(row)['label'] == 'Interrupted'
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text().startswith('Interrupted\nSkipped (not reported):')
    print(None)


def test_restart_recovers_end_when_start_is_outside_rollout_tail(session, tmp_path):
    """Use exact scanner context when a long turn pushes its start outside the UI read tail.

    Parameters: session - tracked lifecycle; tmp_path - isolated account and project.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    _, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    workflow.record_workflow_request(plan, clock['epoch'])
    state['session_context'][str(path)]['turn_id'] = '01a129ed-8641-7890-a0fb-8a2761cfe039'
    state['session_context'][str(path)]['last_completed_turn_id'] = '01a129ed-8641-7890-a0fb-8a2761cfe039'
    with path.open('a') as stream:
        stream.write(json.dumps({'type': 'response_item', 'payload': {'text': 'x' * 270000}}) + '\n')
        stream.write(native_event('task_complete', clock['epoch'] + 2))
    observer = workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state, [row])
    observer.poll()
    assert model.agent_workflow_payload(row)['label'] == 'Complete'
    # The saved plan was already complete, so nothing is reported as skipped.
    assert 'skipped_text' not in model.agent_workflow_payload(row)
    print(None)


@pytest.mark.parametrize('ending,label', [('task_complete', 'Complete'), ('turn_aborted', 'Interrupted')])
def test_native_public_scanner_finishes_workflow(session, tmp_path, ending, label):
    """Exercise scanner completion without relying on the independent observer worker.

    Parameters: session - lifecycle fixture; tmp_path - native account;
        ending - native completion selector; label - independently required display outcome.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} ending={ending} label={label}')
    tracker, state, row, plan, _, clock, path = native_fixture(session, tmp_path)
    tracker.process_session_line(state, path, native_event('task_started', clock['epoch']))
    assert model.agent_workflow_payload(row)['label'] == 'Investigate · Awaiting plan'
    tracker.process_session_line(state, path, native_event(ending, clock['epoch'] + 2))
    assert model.agent_workflow_payload(row)['label'] == label
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text().startswith(label + '\nSkipped (not reported):')
    print(None)


@pytest.mark.parametrize('content', ['{broken', '[]', '{}', 'x' * 4097,
    '{"requested_at_ns": true, "completed_at_ns": 999, "outcome": "Complete"}'])
def test_bad_completion_metadata_preserves_current_turn(session, content):
    """Keep malformed completion files from changing a live turn's public display.

    Parameters: session - isolated project and lifecycle; content - invalid checkpoint content.
    Returns: None.
    """
    print(f'session={session} content={content}')
    _, _, row, plan, _, clock = session
    workflow.record_workflow_request(plan, clock['epoch'])
    before = model.agent_workflow_payload(row)
    plan.with_suffix('.completion.json').write_text(content)
    assert model.agent_workflow_payload(row) == before
    print(None)


@pytest.mark.parametrize('distinct_features', [False, True])
def test_long_plans_group_repeated_skips_in_both_displays(session, distinct_features, monkeypatch):
    """Count repeated skipped stages without inflating the outline or changing progress.

    Parameters: session - isolated tracked session; distinct_features - whether each cycle has its own feature;
        monkeypatch - disables optional background summaries.
    Returns: None.
    """
    print(f'session={session} distinct_features={distinct_features} monkeypatch={monkeypatch}')
    monkeypatch.setattr('kitty_outline_helper.read_workflow_code_summaries', lambda _: ())
    _, _, row, plan, _, clock = session
    saved = write_plan(plan, 'in_progress', clock['epoch'] + 1)
    source = saved.split('| 1 | Write code |', 1)[0]
    for cycle in range(17):
        step = cycle * 3 + 1
        feature = f'recovery-{cycle}' if distinct_features else 'recovery'
        status = 'in_progress' if cycle == 16 else 'complete'
        commit = 'pending' if cycle == 16 else 'complete'
        source += f'| {step} | Write code | {feature} | 3.1 | Check native recovery | skipped | User requested no tests. |\n'
        source += f'| {step+1} | Write code | {feature} | 3.2 | Fix recovery | {status} | Reviewed logs. |\n'
        source += f'| {step+2} | Write code | {feature} | 3.3 | Commit | {commit} | |\n'
    plan.write_text(source)
    progress = model.agent_workflow_payload(row)
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    expected_skip = 'Skipped: Write tests ×17'
    stage = '19.2' if distinct_features else '3.2'
    assert progress['label'] == f'{stage} Write code · 32 out of 34'
    assert progress['skipped_text'] == expected_skip
    assert host.workflow.spec.text().splitlines()[:2] == [progress['label'], expected_skip]
    assert host.workflow.spec.text(details=False) == progress['label']
    assert plan.read_text() == source
    print(None)


def test_long_legacy_skip_lists_report_omitted_actions(session):
    """Bound distinct skips in older plans and leave every reason on disk.

    Parameters: session - isolated tracked session and plan.
    Returns: None.
    """
    print(f'session={session}')
    _, _, row, plan, _, clock = session
    source = write_plan(plan, 'in_progress', clock['epoch'] + 1)
    for step in range(4, 10):
        source += f'| {step} | Write code | Legacy check {step} | skipped | Evidence {step} |\n'
    plan.write_text(source)
    progress = model.agent_workflow_payload(row)
    assert progress['skipped_text'] == 'Skipped: Legacy check 4, Legacy check 5, Legacy check 6, 3 more in plan'
    assert progress['label'] == '3.2 Write code · 1 out of 3'
    assert plan.read_text() == source
    print(None)
