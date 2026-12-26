"""Keep aborted native turns stopped and red independently of pane capture."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json

import pytest
from test_agent_tracker_runtime import load_tracker_module
from agent_status_publisher import build_agent_status_entries
from acc_model_status_bar import build_model_status_payload
from stale_pane_monitor import update_stopped_agents_from_panes

NOW = datetime(2026, 10, 14, 6, 35, tzinfo=timezone.utc)
CAPTURE = (Path(__file__).parent / 'fixtures/reported_interrupted_pane.txt').read_text()


def read_status(state, rows, pane, moment):
    """Read the public publisher and model payload for one captured session.

    Parameters: state - tracked state; rows - session registry; pane - visible capture; moment - reference time.
    Returns: status entry and model row.
    """
    print(f'state={state} rows={rows} pane={pane} moment={moment}')
    entry = build_agent_status_entries(state, rows, now=moment,
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, activity_state={}, rate_limit_status={})[0]
    model = build_model_status_payload([entry], rows, now=moment)['providers'][0]['agents'][0]
    result = entry, model
    print(result)
    return result


@pytest.mark.parametrize('outcome', ['Complete', 'Interrupted'])
def test_mismatched_native_end_cannot_change_current_turn(monkeypatch, tmp_path, outcome):
    """Reject stale end identity and immediately read the still-running current turn.

    Parameters: monkeypatch - isolated effects; tmp_path - temporary rollout; outcome - prior end category.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} tmp_path={tmp_path} outcome={outcome}')
    tracker = load_tracker_module()
    path = tmp_path/'rollout.jsonl'
    agent = {'token': 'current', 'kind': 'codex', 'feature_key': 'fk', 'active_turn': True,
        'active_turn_id': 'current', 'active_started_at': NOW.isoformat()}
    rows = [{'id': 'current', 'kind': 'codex', 'tmux_name': 'acc-current',
        'launch_env': {'ACC_FEATURE_KEY': 'fk'}}]
    state = {'agents': {'current': agent}, 'session_agent_tokens': {str(path): 'current'},
        'session_context': {str(path): {'turn_id': 'current', 'last_completed_turn_id': 'old',
            'workflow_outcome': outcome, 'task_completed_at': (NOW-timedelta(minutes=1)).isoformat(),
            'lifecycle_agent_token': 'current'}}}
    monkeypatch.setattr(tracker, 'append_log', lambda _: None)
    for end in ('turn_aborted', 'task_complete'):
        tracker.process_session_line(state,path,json.dumps({'type':'event_msg','timestamp':NOW.isoformat(),
            'payload':{'type':end,'turn_id':'old'}}))
        update_stopped_agents_from_panes(state, rows, now=NOW,
            capture_pane=lambda _: '› \n', tmux_has_session=lambda _: True)
        entry, model = read_status(state, rows, '› \n', NOW)
        assert entry.phase == 'RUNNING'
        assert model['run_active'] is True
    print(None)


@pytest.mark.parametrize('reverse', [False, True])
def test_scan_duplicate_cannot_replace_native_interruption_owner(reverse):
    """Use the same lifecycle owner for native stop, model payload and speech.

    Parameters: reverse - insertion order of native and scanned duplicate records.
    Returns: None.
    """
    print(f'reverse={reverse}')
    native={'token':'native','kind':'codex','feature_key':'duplicate','active_turn':False,
        'active_started_at':(NOW-timedelta(minutes=1)).isoformat(),'model_name':'GPT 6 point 1 Sol',
        'project_name':'Agent command center','voice':'af_kore'}
    scan={'token':'scan','kind':'codex','feature_key':'duplicate','discovered':True}
    records=[('native',native),('scan',scan)]
    state={'agents':dict(reversed(records) if reverse else records),
        'session_context':{'rollout':{'lifecycle_agent_token':'native','turn_id':'turn',
            'last_completed_turn_id':'turn','workflow_outcome':'Interrupted','task_completed_at':NOW.isoformat()}}}
    rows=[{'id':'duplicate','kind':'codex','tmux_name':'acc-duplicate',
        'launch_env':{'ACC_FEATURE_KEY':'duplicate'}}]
    calls=[]
    count=update_stopped_agents_from_panes(state,rows,now=NOW,
        capture_pane=lambda _:None,tmux_has_session=lambda _:True,
        run_agent_tts=lambda argv:calls.append(argv) or 0,agent_tts_available=lambda:True,
        resolve_agent_workspace=lambda *_:'5')
    entry,model=read_status(state,rows,None,NOW)
    assert entry.phase=='INTERRUPTED'
    assert entry.run_token=='native'
    assert model['run_active'] is False
    assert native['native_interrupted_at']==NOW.isoformat()
    assert not scan.get('run_phase')
    assert count==1 and len(calls)==1
    assert calls[0][calls[0].index('--voice')+1]=='af_kore'
    assert update_stopped_agents_from_panes(state,rows,now=NOW+timedelta(seconds=1),
        capture_pane=lambda _:None,tmux_has_session=lambda _:True,
        run_agent_tts=lambda argv:calls.append(argv) or 0,agent_tts_available=lambda:True)==0
    assert len(calls)==1
    print(None)
