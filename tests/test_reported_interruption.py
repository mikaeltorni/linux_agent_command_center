"""Regressions captured from the actual Confirm task close interruption."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from agent_status_publisher import build_agent_status_entries
from stale_pane_monitor import interrupted_pane_message, update_stopped_agents_from_panes

CAPTURE = (Path(__file__).parent / 'fixtures/reported_interrupted_pane.txt').read_text()
BANNER = '■ Conversation interrupted - use /feedback if something went wrong'
NOW = datetime(2026, 10, 14, 6, 35, tzinfo=timezone.utc)


def test_exact_reported_pane_detects_current_interruption():
    """Read the current banner through real 5h, shortcuts and warnings chrome.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    assert interrupted_pane_message(CAPTURE) == BANNER
    print(None)


@pytest.mark.parametrize('suffix', [CAPTURE, CAPTURE.replace('› Ask Codex to do anything', '› unsent text'),
    CAPTURE.replace('⚠ 4 warnings · f2 to view', '⚠ 3 warnings · f2 to view')])
def test_reported_interruption_publishes_and_survives_repaint(suffix):
    """Keep the captured interruption visible through tracker and public publisher ticks.

    Parameters: suffix - terminal capture including current chrome and composer.
    Returns: None.
    """
    print(f'suffix={suffix}')
    agent = {'token': 'reported', 'feature_key': 'reported', 'kind': 'codex', 'active_turn': False,
             'active_started_at': '2026-10-14T06:09:06.812+00:00',
             'active_completed_at': '2026-10-14T06:30:12.192193+00:00'}
    state = {'agents': {'reported': agent}}
    rows = [{'id': 'reported', 'tmux_name': 'acc-reported', 'kind': 'codex',
             'launch_env': {'CODEX_AGENT_FEATURE_KEY': 'reported'}}]
    activity = {}
    for seconds in (0, 1, 20):
        moment = NOW + timedelta(seconds=seconds)
        update_stopped_agents_from_panes(state, rows, now=moment,
            capture_pane=lambda _: suffix, tmux_has_session=lambda _: True)
        entry = build_agent_status_entries(state, rows, now=moment,
            capture_pane=lambda _: suffix, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, activity_state=activity, rate_limit_status={})[0]
        assert entry.phase == 'INTERRUPTED'
        assert entry.as_dict(now=moment)['run_active'] is False
    print(None)


@pytest.mark.parametrize('pane', ['', '› Discuss Conversation interrupted\n',
    CAPTURE.replace(BANNER, '• Discussed Conversation interrupted as a status.'),
    CAPTURE.replace(BANNER, BANNER + '\n› continue\n• Real resumed work')])
def test_reported_footer_does_not_make_prose_or_old_banner_current(pane):
    """Reject absent, quoted and historical interruption evidence after footer parsing.

    Parameters: pane - empty, quoted or resumed capture.
    Returns: None.
    """
    print(f'pane={pane}')
    assert interrupted_pane_message(pane) is None
    print(None)
