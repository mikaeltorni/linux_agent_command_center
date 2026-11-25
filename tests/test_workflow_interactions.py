"""Public regressions for retained tasks and separate conversational activity."""

import argparse
import json
from datetime import datetime, timezone

import pytest

import acc_model_status_bar as model
import agent_workflow_status as workflow
from test_kitty_outline import _host_with_mock_display
from test_native_workflow_start import native_event, native_fixture
from test_workflow_followup_reset import session, submit_prompt, write_plan
from test_workflow_goal_continuation import goal_start


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Keep optional display summaries away from external services.
    Parameters: monkeypatch - isolated dependency override.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    monkeypatch.setattr('workflow_code_summaries.summarize_code_action', lambda *a, **k: '')
    print(None)


@pytest.mark.parametrize('prompt', ['continue', 'cont', 'resume', 'Continue after reboot'])
def test_continue_keeps_task_and_survives_end(session, prompt):
    """Resume earlier work after authoring a new workflow for an idle prompt.
    Parameters: session - isolated tracker; prompt - explicit continuation.
    Returns: None.
    """
    print(f'session={session} prompt={prompt}')
    tracker, state, row, plan, other, clock = session
    original = write_plan(plan, 'in_progress', clock['epoch'] - 1)
    assert submit_prompt(tracker, 'resume-turn', prompt) == 0
    assert model.agent_workflow_payload(row)['label'] == 'Establish worktree · Awaiting plan'
    assert next(plan.parent.glob('first.*.previous.md')).read_text() == original
    write_plan(plan, 'in_progress', clock['epoch'] + 1)
    progress = model.agent_workflow_payload(row)
    assert progress['label'] == '3.2 Write code · 1 out of 3'
    assert progress['interaction']['mode'] == 'continue'
    clock['epoch'] += 2
    assert tracker.cmd_turn_complete(argparse.Namespace(token='owned',queue_id='',turn_id='resume-turn',status=0)) == 0
    progress = model.agent_workflow_payload(row)
    assert progress['label'] == 'Task pending · 3.2 Write code · 1 out of 3'
    assert progress['fraction'] < 1
    assert progress['interaction']['state'] == 'complete'
    assert plan.read_text() == original
    print(None)


@pytest.mark.parametrize('source', ['hook','scanner','observer','reboot'])
def test_question_preserves_task_and_has_distinct_indicator(session, tmp_path, source):
    """Observe questions through all native paths and preserve their task progress.
    Parameters: session - private tracker; tmp_path - account root; source - lifecycle path.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path} source={source}')
    tracker, state, row, plan, other, clock, path = native_fixture(session,tmp_path)
    original = write_plan(plan,'in_progress',clock['epoch']-1)
    other_bytes=other.read_bytes()
    prompt='What remains unfinished after reboot?'
    start=goal_start(clock['epoch'],'question-turn')
    message=json.dumps({'timestamp':datetime.fromtimestamp(clock['epoch']+.1,timezone.utc).isoformat(),
        'type':'response_item','payload':{'type':'message','role':'user',
        'content':[{'type':'input_text','text':prompt}]}})+'\n'
    observer=workflow.NativeWorkflowStarts(tmp_path)
    observer.refresh(state,[row]);observer.poll()
    if source=='hook':
        tracker.process_session_line(state,path,start)
        clock['epoch'] += .1
        submit_prompt(tracker,'',prompt)
    elif source=='scanner':
        tracker.process_session_line(state,path,start)
        tracker.process_session_line(state,path,message)
    else:
        with path.open('a') as stream:stream.write(start+message)
        if source=='reboot':
            tracker.recover_registered_session_turns(state,[path])
            with path.open('a') as stream:stream.write(json.dumps({'text':'x'*270000})+'\n')
            observer=workflow.NativeWorkflowStarts(tmp_path);observer.refresh(state,[row])
        observer.poll()
    current=model.agent_workflow_payload(row)
    assert current['label']=='Updating plan · 3.2 Write code · 1 out of 3'
    assert current['interaction']=={'mode':'steering','state':'active','label':'Updating plan'}
    host,_=_host_with_mock_display();host.set_workflow_project(str(plan))
    assert host.workflow.spec.text().splitlines()[0]==current['label']
    workflow.record_workflow_completion(plan,clock['epoch']+2,'Complete')
    after=model.agent_workflow_payload(row)
    assert after['label']=='Question answered · 3.2 Write code · 1 out of 3'
    assert after['completed']==current['completed'] and after['total']==current['total']
    assert after['interaction']['state']=='complete'
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines()[0]==after['label']
    snapshot=model.build_model_status_payload([{'kind':'codex','phase':'DONE','tmux_name':'acc-first',
        'ready_completed_at':datetime.fromtimestamp(clock['epoch']+2,timezone.utc).isoformat()}],
        [row],worktree_for=lambda _:str(tmp_path))
    assert snapshot['providers'][0]['agents'][0]['workflow']['label']==after['label']
    assert plan.read_text() == original + f'\n\n> Follow-up received: {prompt}\n'
    assert other.read_bytes() == other_bytes
    print(None)


@pytest.mark.parametrize('prompt,mode', [('Why did the fix fail?','question'),
    ('What remains? Fix the bug.','task'),('Can you implement this?','task'),
    ('status','question'),('continue','continue')])
def test_prompt_modes_use_public_hooks(session,prompt,mode):
    """Distinguish conversational words from actual implementation requests.
    Parameters: session - isolated lifecycle; prompt - submitted text; mode - independent activity.
    Returns: None.
    """
    print(f'session={session} prompt={prompt} mode={mode}')
    tracker,_,row,plan,_,clock=session
    write_plan(plan,'in_progress',clock['epoch']-1)
    submit_prompt(tracker,'new',prompt)
    progress=model.agent_workflow_payload(row)
    assert workflow.read_workflow_request(plan)['mode']==mode,(prompt,progress)
    print(None)


def test_question_without_plan_still_has_conversational_status(session):
    """Avoid inventing programming stages for a question with no task plan.
    Parameters: session - private lifecycle and missing plan.
    Returns: None.
    """
    print(f'session={session}')
    tracker,_,row,plan,_,clock=session
    submit_prompt(tracker,'q','What is the status?')
    progress=model.agent_workflow_payload(row)
    assert progress['label']=='Establish worktree · Awaiting plan'
    assert progress['available'] is False
    workflow.record_workflow_completion(plan,clock['epoch']+2,'Complete')
    progress=model.agent_workflow_payload(row)
    assert progress['label']=='Question answered'
    assert progress['completed']==progress['total']==0
    host,_=_host_with_mock_display();host.set_workflow_project(str(plan))
    assert host.workflow.spec.text()=='Question answered'
    print(None)


def test_reboot_migrates_legacy_goal_checkpoint_from_native_history(session,tmp_path):
    """Recover the actual pre-reboot task boundary instead of retaining a bad reset.
    Parameters: session - isolated tracker; tmp_path - independent account history.
    Returns: None.
    """
    print(f'session={session} tmp_path={tmp_path}')
    tracker,state,row,plan,_,clock,path=native_fixture(session,tmp_path)
    start=native_event('task_started',clock['epoch']-10,'original')
    resumed=goal_start(clock['epoch']+2,'resumed')
    path.write_text(start+resumed)
    original=write_plan(plan,'in_progress',clock['epoch']-1)
    plan.with_suffix('.request.json').write_text(json.dumps({'requested_at_ns':int((clock['epoch']+2)*1_000_000_000)}))
    tracker.recover_registered_session_turns(state,[path])
    assert model.agent_workflow_payload(row)['label']=='3.2 Write code · 1 out of 3'
    assert workflow.read_workflow_request(plan)['mode']=='continue'
    assert plan.read_text()==original
    print(None)


def test_project_guidance_preserves_continuation_and_question_plans():
    """Keep project instructions aligned with the native workflow policy.
    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    from pathlib import Path
    guidance=(Path(__file__).resolve().parents[1]/'AGENTS.md').read_text()
    assert 'Read the authoritative plan at the start of every turn' in guidance
    assert 'Questions use a separate interaction indicator' in guidance
    assert 'A new prompt resets the meter' not in guidance
    print(None)
