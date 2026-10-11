"""Public regressions for interrupted panes and every ACC status consumer."""
from datetime import datetime, timedelta, timezone

import pytest
from agent_status_publisher import build_agent_status_entries
from acc_model_status_bar import build_model_status_payload
from kitty_outline import resolve_outline_color
from stale_pane_monitor import interrupted_pane_message, update_stopped_agents_from_panes

NOW = datetime(2026, 10, 11, 12, tzinfo=timezone.utc)
BANNER = '■ Conversation interrupted - use /feedback if something went wrong.'
NOTICES = ('⚠ Heads up, you have less than 10% of your weekly limit left. Run /status for a breakdown.\n'
           '⚠ Heads up, you have less than 25% of your 5h limit left. Run /status for a breakdown.\n')
PANE = f'{BANNER}\n\n{NOTICES}⚠ weekly limit: 7% left\n\n› c\n\nGPT-6.1-Sol medium · +26 -3\n'
ROWS = [{'id': 'interrupted', 'kind': 'codex', 'tmux_name': 'acc-interrupted',
         'launch_env': {'CODEX_AGENT_FEATURE_KEY': 'fk'}}]


def published(state, pane, moment=NOW, quota=None, activity=None):
    """Read one terminal through the public status publisher.

    Parameters: state - tracker snapshot; pane - capture; moment - clock; quota - poller snapshot; activity - pane history.
    Returns: the published terminal status.
    """
    print(f'state={state} pane={pane} moment={moment} quota={quota} activity={activity}')
    result = build_agent_status_entries(
        state, ROWS, now=moment, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=quota or {}, activity_state=activity if activity is not None else {},
        inactive_done_seconds=0,
    )[0]
    print(result)
    return result


@pytest.mark.parametrize('pane', [PANE, f'{BANNER}\n{NOTICES}› \n', f'{BANNER}\n› unsent follow-up\n'])
def test_current_interrupt_survives_notices_and_drafts(pane):
    """Keep interruption ahead of drafts and non-content notices.

    Parameters: pane - current interrupted capture.
    Returns: None.
    """
    print(f'pane={pane}')
    assert interrupted_pane_message(pane) == BANNER
    assert published({'agents': {}}, pane).phase == 'INTERRUPTED'
    print(None)


@pytest.mark.parametrize('focused', [False, True])
@pytest.mark.parametrize('limited', [False, True])
def test_interrupt_outline_is_red_even_focused_or_limited(focused, limited):
    """Preserve red interruption on both outline surfaces despite overrides.

    Parameters: focused - selected terminal; limited - account blocked.
    Returns: None.
    """
    print(f'focused={focused} limited={limited}')
    assert resolve_outline_color((1, 2, 3), 'INTERRUPTED', focused=focused, rate_limited=limited).hex_rgb == 'ef4444'
    print(None)


def test_interrupt_beats_quota_and_stale_start_and_completion_hooks():
    """Publish interruption through the taskbar payload despite stale hook state.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    quota = {'clis': {'codex': {'windows': [{'label': 'week', 'used_percent': 100, 'resets_at': NOW.timestamp() + 600}]}}}
    for active in (False, True):
        agent = {'token': 'tok', 'kind': 'codex', 'feature_key': 'fk', 'active_turn': active,
                 'active_turn_id': 'old', 'active_started_at': (NOW - timedelta(seconds=30)).isoformat(),
                 'active_completed_at': NOW.isoformat()}
        state = {'agents': {'tok': agent}}
        entry = published(state, PANE, quota=quota)
        assert entry.phase == 'INTERRUPTED'
        payload = build_model_status_payload([entry], [], now=NOW)
        assert payload['providers'][0]['agents'][0]['phase'] == 'INTERRUPTED'
    print(None)


def test_tracker_interrupt_latch_and_new_hook_recovery():
    """Keep an interruption stable, then trust a newer native start through repeated redraws.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    agent = {'token': 'tok', 'kind': 'codex', 'feature_key': 'fk', 'active_turn': True,
             'active_turn_id': 'old', 'active_started_at': (NOW - timedelta(seconds=30)).isoformat()}
    state = {'agents': {'tok': agent}}
    activity = {}
    for elapsed in (0, 2, 10):
        moment = NOW + timedelta(seconds=elapsed)
        assert update_stopped_agents_from_panes(state, ROWS, now=moment, capture_pane=lambda _: PANE,
                                               tmux_has_session=lambda _: True) == 0
        assert published(state, PANE, moment, activity=activity).phase == 'INTERRUPTED'
        assert agent['stopped_at'] == NOW.isoformat()
    # A completion receipt or pane repaint alone is not a resumed start.
    agent['active_completed_at'] = (NOW + timedelta(seconds=11)).isoformat()
    assert published(state, PANE, NOW + timedelta(seconds=11), activity=activity).phase == 'INTERRUPTED'
    agent['active_turn_id'] = 'new'
    agent['active_started_at'] = (NOW + timedelta(seconds=12)).isoformat()
    for elapsed in (12, 13, 14):
        moment = NOW + timedelta(seconds=elapsed)
        update_stopped_agents_from_panes(state, ROWS, now=moment, capture_pane=lambda _: PANE,
                                        tmux_has_session=lambda _: True)
        assert published(state, PANE, moment, activity=activity).phase == 'RUNNING'
        assert agent.get('run_phase') != 'INTERRUPTED'
    # Once real output displaces the old banner a subsequent interruption is new.
    resumed = f'{BANNER}\n› continue\n• Working again\n› \n'
    update_stopped_agents_from_panes(state, ROWS, now=NOW + timedelta(seconds=15),
                                    capture_pane=lambda _: resumed, tmux_has_session=lambda _: True)
    update_stopped_agents_from_panes(state, ROWS, now=NOW + timedelta(seconds=16),
                                    capture_pane=lambda _: PANE, tmux_has_session=lambda _: True)
    assert published(state, PANE, NOW + timedelta(seconds=16), activity=activity).phase == 'INTERRUPTED'
    print(None)


@pytest.mark.parametrize('pane', [f'› explain Conversation interrupted\n',
    f'{BANNER}\n› continue\n• Resumed assistant work\n› \n',
    f'• The phrase Conversation interrupted is a status banner.\n› \n'])
def test_old_or_quoted_interrupt_is_not_current(pane):
    """Reject task prose and banners displaced by resumed content.

    Parameters: pane - historical or quoted capture.
    Returns: None.
    """
    print(f'pane={pane}')
    assert interrupted_pane_message(pane) is None
    assert published({'agents': {}}, pane).phase != 'INTERRUPTED'
    print(None)
