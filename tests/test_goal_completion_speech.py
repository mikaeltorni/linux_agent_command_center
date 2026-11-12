"""Public completion regressions for native goals continuing between turns."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

import agent_status_publisher as publisher
from test_agent_tracker_runtime import load_tracker_module


def goal_account(home, status):
    """Persist a native-shaped goal in an isolated account.

    Parameters: home - account directory; status - goal lifecycle status.
    Returns: None.
    """
    print(f"home={home} status={status}")
    home.mkdir(exist_ok=True)
    with sqlite3.connect(home / 'goals_1.sqlite') as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS thread_goals (thread_id TEXT PRIMARY KEY, status TEXT, created_at_ms INTEGER)')
        connection.execute('INSERT OR REPLACE INTO thread_goals VALUES (?, ?, ?)', ('goal-thread', status, 1000))
    print(None)


@pytest.mark.parametrize('pending', [False, True])
def test_goal_hooks_stay_silent_until_goal_completed(tmp_path, monkeypatch, pending):
    """Suppress repeated active-goal hooks without consuming final speech or workflow.

    Parameters: tmp_path - isolated accounts/state; monkeypatch - external effects; pending - watcher reached task_complete first.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} pending={pending}")
    tracker = load_tracker_module()
    home = tmp_path / 'selected-account'
    old_home = tmp_path / 'old-account'
    goal_account(home, 'active')
    goal_account(old_home, 'complete')
    agent = dict(token='run', kind='codex', feature_key='launch-key', codex_home=str(old_home),
                 voice='af_bella', label='Codex', active_turn=not pending, active_turn_id='turn-1',
                 session_completion_pending_hook=pending, session_completion_turn_id='turn-1')
    state = {'agents': {'run': agent}}
    rows = [dict(kind='codex', runtime_session_id='goal-thread',
                 launch_env={'CODEX_AGENT_FEATURE_KEY':'launch-key', 'CODEX_HOME':str(home)})]
    speech, workflows = [], []

    @contextmanager
    def locked():
        """Expose isolated tracker state to the command handler.

        Parameters: none.
        Returns: context yielding mutable state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker, 'locked_state', locked)
    monkeypatch.setattr(tracker, 'list_sessions', lambda: rows)
    monkeypatch.setattr(tracker, 'append_log', lambda _: None)
    monkeypatch.setattr(tracker, 'finish_agent_workflow', lambda *args: workflows.append(args))
    monkeypatch.setattr(tracker, 'announce_finish_async', lambda *args, **kwargs: speech.append((args, kwargs)))
    monkeypatch.setattr(tracker, 'final_turn_completion_message', lambda *args: 'done')
    monkeypatch.setattr(tracker, 'stored_completion_message', lambda *args: '')
    for turn in ('turn-1', 'turn-2'):
        agent.update(active_turn=not pending, active_turn_id=turn,
                     session_completion_pending_hook=pending, session_completion_turn_id=turn)
        args = tracker.parse_args(['turn-complete', '--token', 'run', '--turn-id', turn])
        assert args.func(args) == 0
        assert speech == [], turn
        assert workflows == [], turn
        assert state.get('finish_announcements', {}) == {}, turn
        snapshot = publisher.hook_running_snapshot(state, state_dir=tmp_path)
        assert snapshot['entries'][0]['goal_active'] is True
        assert args.func(args) == 0
        assert speech == [], turn
    goal_account(home, 'complete')
    goal_account(old_home, 'active')  # An abandoned account copy must not suppress the selected one.
    agent.update(active_turn=True, active_turn_id='final')
    args = tracker.parse_args(['turn-complete', '--token', 'run', '--turn-id', 'final'])
    assert args.func(args) == 0
    assert len(speech) == 1
    assert len(workflows) == 1
    assert publisher.hook_running_snapshot(state, state_dir=tmp_path)['entries'][0]['goal_active'] is False
    assert args.func(args) == 0
    assert len(speech) == 1
    print(None)


def test_first_hook_uses_native_thread_before_registry_binding(tmp_path, monkeypatch):
    """Use inherited exact hook identity when registry capture has not run yet.

    Parameters: tmp_path - native account; monkeypatch - hook environment and side effects.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    goal_account(tmp_path, 'active')
    agent = dict(token='first', kind='codex', codex_home=str(tmp_path), active_turn=True,
                 active_turn_id='turn', voice='af_bella')
    state = {'agents':{'first':agent}}
    calls = []

    @contextmanager
    def locked():
        """Yield the first turn's isolated state.

        Parameters: none.
        Returns: context yielding mutable tracker state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setenv('CODEX_AGENT_RUN_ID', 'first')
    monkeypatch.setenv('CODEX_THREAD_ID', 'goal-thread')
    monkeypatch.setattr(tracker, 'locked_state', locked)
    monkeypatch.setattr(tracker, 'list_sessions', lambda: [])
    monkeypatch.setattr(tracker, 'append_log', lambda _: None)
    monkeypatch.setattr(tracker, 'announce_finish_async', lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(tracker, 'finish_agent_workflow', lambda *args: calls.append(args))
    args = tracker.parse_args(['turn-complete', '--token', 'first', '--turn-id', 'turn'])
    assert args.func(args) == 0
    assert calls == []
    assert agent['goal_completion_deferred'] is True
    print(None)


@pytest.mark.parametrize('status,expected', [('active', 0), ('complete', 1), ('paused', 1), ('blocked', 1)])
def test_announce_checks_exact_goal_before_dedupe(tmp_path, monkeypatch, status, expected):
    """Gate the direct hook announcement on its own native goal only.

    Parameters: tmp_path - isolated home; monkeypatch - speech replacements; status - native status; expected - speech count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} status={status} expected={expected}")
    tracker = load_tracker_module()
    goal_account(tmp_path, status)
    calls, dedupe = [], []
    monkeypatch.setattr(tracker, 'list_sessions', lambda: [])
    monkeypatch.setattr(tracker, 'append_log', lambda _: None)
    monkeypatch.setattr(tracker, 'announce_recently_spoken', lambda *args: dedupe.append(args) or False)
    monkeypatch.setattr(tracker, 'run_agent_tts', lambda argv: calls.append(argv))
    args = tracker.parse_args(['announce', '--event', 'finish', '--voice', 'af_bella',
                              '--codex-home', str(tmp_path), '--feature-key', 'goal-thread',
                              '--completion-message', 'done'])
    assert args.func(args) == 0
    assert len(calls) == expected
    assert len(dedupe) == expected
    args.feature_key = 'unrelated-thread'
    assert args.func(args) == 0
    assert len(calls) == expected + 1
    print(None)


def test_global_finish_waits_through_active_goal_gap(tmp_path):
    """Keep the global finish transition armed during a goal's between-turn gap.

    Parameters: tmp_path - isolated transition ledger.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    moment = datetime.now(timezone.utc)
    running = {'updated_at':moment.isoformat(), 'entries':[{'phase':'RUNNING', 'goal_active':True}]}
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    for seconds in (1, 301, 601):
        gap = {'updated_at':(moment+timedelta(seconds=seconds)).isoformat(),
               'entries':[{'phase':'DONE', 'goal_active':True}]}
        assert publisher.claim_all_agents_finished(gap, state_dir=tmp_path) is False
    finished = {'updated_at':(moment+timedelta(seconds=602)).isoformat(),
                'entries':[{'phase':'DONE', 'goal_active':False}]}
    assert publisher.claim_all_agents_finished(finished, state_dir=tmp_path) is True
    finished['updated_at'] = (moment+timedelta(seconds=603)).isoformat()
    assert publisher.claim_all_agents_finished(finished, state_dir=tmp_path) is False
    print(None)


def test_newer_native_observation_releases_old_hook_deferral(tmp_path, monkeypatch):
    """Allow later goal pause/deletion observations to clear a between-turn deferral.

    Parameters: tmp_path - isolated state; monkeypatch - published snapshot replacement.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    moment = datetime.now(timezone.utc)
    state = {'agents':{'run':{'active_turn':False, 'goal_completion_deferred':True,
                              'goal_completion_checked_at':moment.isoformat()}}}
    published = {'updated_at':(moment+timedelta(seconds=1)).isoformat(),
                 'entries':[{'run_token':'run', 'phase':'DONE', 'goal_active':False}]}
    monkeypatch.setattr(publisher, 'read_status_snapshot', lambda _: published)
    snapshot = publisher.hook_running_snapshot(state, state_dir=tmp_path)
    assert snapshot['entries'][0]['goal_active'] is False
    state['agents']['run']['goal_completion_checked_at'] = (moment+timedelta(seconds=2)).isoformat()
    assert publisher.hook_running_snapshot(state, state_dir=tmp_path)['entries'][0]['goal_active'] is True
    print(None)
