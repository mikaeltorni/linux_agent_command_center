"""Public interrupted speech delivery, dedupe and completion-hook regressions."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json

import pytest
from stale_pane_monitor import update_stopped_agents_from_panes
from agent_status_publisher import build_agent_status_entries
from test_agent_tracker_runtime import load_tracker_module

NOW = datetime(2026, 10, 14, 7, tzinfo=timezone.utc)
PANE = (Path(__file__).parent/'fixtures/reported_interrupted_pane.txt').read_text()


def speech_tick(state, rows, pane, calls, moment=NOW, result=0, available=True):
    """Run the public blocked-session monitor with an isolated speech engine.

    Parameters: state - tracked agents; rows - registry; pane - capture; calls - captured argv;
        moment - clock; result - engine exit; available - installation state.
    Returns: the count of successfully announced blocked events.
    """
    print(f'state={state} rows={rows} pane={pane} calls={calls} moment={moment} result={result} available={available}')
    count = update_stopped_agents_from_panes(state, rows, now=moment,
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        run_agent_tts=lambda argv: calls.append(argv) or result,
        agent_tts_available=lambda: available, resolve_agent_workspace=lambda *_: '5')
    entries = build_agent_status_entries(state, rows, now=moment, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state={})
    assert entries[0].phase == 'INTERRUPTED'
    assert entries[0].as_dict(now=moment)['run_active'] is False
    print(count)
    return count


def session(native=False):
    """Create isolated pane or native interruption evidence for one real-shaped session.

    Parameters: native - seed the matched native aborted turn.
    Returns: mutable state, registry and agent.
    """
    print(f'native={native}')
    agent = {'token':'speech', 'kind':'codex','feature_key':'speech','model_name':'GPT 6 point 1 Sol',
        'project_name':'Agent command center','voice':'af_kore','codex_home':'/tmp/test-account',
        'active_turn':False, 'active_started_at':(NOW-timedelta(minutes=1)).isoformat()}
    state = {'agents':{'speech':agent}}
    rows = [{'id':'speech','kind':'codex','tmux_name':'acc-speech',
        'launch_env':{'CODEX_AGENT_FEATURE_KEY':'speech'}}]
    if native:
        state['session_context']={'rollout':{'lifecycle_agent_token':'speech','turn_id':'first',
            'last_completed_turn_id':'first','task_completed_at':NOW.isoformat(),'workflow_outcome':'Interrupted'}}
    result = state, rows, agent
    print(result)
    return result


@pytest.mark.parametrize('pane,native', [(PANE,False),(PANE,True),(None,True),('',True)])
def test_interruption_speaks_once_with_model_project_voice_and_workspace(pane,native):
    """Speak the stopped interruption exactly once, including after monitor restart.

    Parameters: pane - visible or unavailable capture; native - exact native proof.
    Returns: None.
    """
    print(f'pane={pane} native={native}')
    state,rows,agent=session(native)
    calls=[]
    assert speech_tick(state,rows,pane,calls)==1
    assert len(calls)==1
    argv=calls[0]
    text=argv[argv.index('--text')+1]
    assert 'GPT 6 point 1 Sol' in text
    assert 'Agent command center' in text
    assert 'interrupted' in text.lower() and 'stopped' in text.lower()
    assert '/feedback' not in text and '/status' not in text
    assert argv[argv.index('--voice')+1]=='af_kore'
    assert argv[argv.index('--workspace')+1]=='5'
    assert argv[argv.index('--codex-home')+1]=='/tmp/test-account'
    for seconds in (1,10,3600):
        # JSON round-trip simulates an actual persisted monitor restart.
        state=json.loads(json.dumps(state))
        assert speech_tick(state,rows,pane,calls,NOW+timedelta(seconds=seconds))==0
        assert len(calls)==1
    print(None)


@pytest.mark.parametrize('available,result', [(False,0),(True,7)])
def test_interruption_retries_after_unavailable_or_failed_speech(available,result):
    """Leave unsuccessful delivery unconsumed while retaining stopped status.

    Parameters: available - engine installation; result - failed engine code.
    Returns: None.
    """
    print(f'available={available} result={result}')
    state,rows,_=session(True)
    calls=[]
    assert speech_tick(state,rows,None,calls,available=available,result=result)==0
    assert len(calls)==int(available)
    assert speech_tick(state,rows,None,calls,NOW+timedelta(seconds=1))==1
    assert len(calls)==int(available)+1
    assert speech_tick(state,rows,None,calls,NOW+timedelta(seconds=2))==0
    print(None)


def test_new_aborted_turn_rearms_identical_banner_without_intermediate_capture():
    """Announce a second interrupted turn even when no resumed frame was sampled.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    state,rows,agent=session(True)
    calls=[]
    assert speech_tick(state,rows,PANE,calls)==1
    agent['active_started_at']=(NOW+timedelta(seconds=10)).isoformat()
    state['session_context']['rollout'].update(turn_id='second',last_completed_turn_id='second',
        task_completed_at=(NOW+timedelta(seconds=11)).isoformat())
    assert speech_tick(state,rows,PANE,calls,NOW+timedelta(seconds=11))==1
    assert len(calls)==2
    assert speech_tick(state,rows,PANE,calls,NOW+timedelta(seconds=12))==0
    print(None)


def test_late_completion_hook_does_not_say_interrupted_work_finished(monkeypatch):
    """Consume a matching delayed end hook without speaking a false finish.

    Parameters: monkeypatch - isolated state lock and speech effects.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}')
    tracker=load_tracker_module()
    state,rows,agent=session(True)
    agent.update(session_completion_pending_hook=True,session_completion_turn_id='first')
    calls=[]

    @contextmanager
    def locked():
        """Yield the isolated live-shaped tracker state.

        Parameters: none.
        Returns: context yielding mutable state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker,'locked_state',locked)
    monkeypatch.setattr(tracker,'append_log',lambda _:None)
    monkeypatch.setattr(tracker,'finish_agent_workflow',lambda *_:False)
    monkeypatch.setattr(tracker,'update_all_finished_announcement',lambda *_:None)
    monkeypatch.setattr(tracker,'spawn_agent_tts',lambda argv,**_:calls.append(argv))
    args=tracker.parse_args(['turn-complete','--token','speech','--turn-id','first'])
    assert args.func(args)==0
    assert calls==[]
    assert speech_tick(state,rows,None,[],NOW)==1
    assert args.func(args)==0
    assert calls==[]
    print(None)
