"""Check the Super+section CLI against the taskbar's confirmed-turn contract."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import window_selector
from rust_tools import tool_path
from window_index_files import IndexedWindow, publish_window_index

NOW = '2026-10-08T14:00:00+00:00'
RECENT = '2026-10-08T13:59:50+00:00'
OLD = '2026-10-08T08:59:29.037679+00:00'


SHIFT = timedelta()


@pytest.fixture(autouse=True)
def current_clock():
    """Move the fixture times so that NOW is the real present.

    Parameters: none.
    Returns: None.
    """
    global SHIFT
    print("parameters=none")
    tool_path("acc-focus-window")
    SHIFT = datetime.now(timezone.utc) - datetime.fromisoformat(NOW)
    print(None)


def live(stamp):
    """Shift one fixture time to the real present.

    Parameters: stamp - ISO time, or text that is none.
    Returns: the shifted time, or the same text.
    """
    print(f"stamp={stamp!r}")
    try:
        result = (datetime.fromisoformat(stamp) + SHIFT).isoformat()
    except ValueError:
        result = stamp
    print(result)
    return result


def publish(tmp_path, monkeypatch, ready=OLD, previous=None, worked=None):
    """Publish one confirmed-turn fixture in a fresh state directory.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    ready - confirmed completion marker; previous - saved taskbar decision;
    worked - unrelated work-history timestamp.
    Returns: the numbered terminal.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} ready={ready!r} previous={previous!r} worked={worked!r}')
    monkeypatch.setenv('ACC_STATE_DIR', str(tmp_path))
    if previous and 'completedAt' in previous:
        previous = {**previous, 'completedAt': live(previous['completedAt'])}
    window = IndexedWindow('note', 1, 101, 0, 0, 0, 640, 480)
    publish_window_index([window], tmp_path / 'outline_window_index.json')
    agent = dict(key='agent', session_id='session', tmux_name='acc-test',
                 phase='DONE', ready_completed_at=live(ready),
                 last_worked_at=live(worked or '2026-10-08T08:59:34.508514+00:00'))
    (tmp_path / 'agent_status_snapshot.json').write_text(json.dumps({'entries': [
        dict(note_id='note', key='agent', tmux_name='acc-test', phase='DONE')]}))
    (tmp_path / 'model_status_bar.json').write_text(json.dumps({'providers': [{'agents': [agent]}]}))
    if previous is not None:
        (tmp_path / 'model-status-unread.json').write_text(json.dumps([['session', previous]]))
    print(window)
    return window


def invoke(calls):
    """Run the hotkey CLI with captured X11 operations.

    Parameters: calls - list receiving simulated X11 argv.
    Returns: the public CLI exit status.
    """
    print(f'calls={calls!r}')

    def run(argv, **kwargs):
        """Simulate probes and successful activation without desktop effects.

        Parameters: argv - X11 command; kwargs - subprocess options.
        Returns: a successful subprocess result.
        """
        print(f'argv={argv!r} kwargs={kwargs!r}')
        calls.append(argv)
        result = subprocess.CompletedProcess(argv, 0, stdout='0' if argv[1] == 'get_desktop' else '999')
        print(result)
        return result

    result = window_selector.main(['--next-unviewed'], which=lambda _: '/usr/bin/xdotool', run=run)
    print(result)
    return result


@pytest.mark.parametrize('ready', [OLD, '2026-10-08T08:59:28.253000+00:00'])
def test_read_confirmed_turn_ignores_work_history(tmp_path, monkeypatch, ready):
    """Skip the reported read completion despite later work-history time.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    ready - equal or earlier confirmed marker observed on the live system.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} ready={ready!r}')
    publish(tmp_path, monkeypatch, ready, dict(phase='DONE', unread=False, confirmed=True, completedAt=OLD))
    calls = []
    assert invoke(calls) == 1
    assert all(call[1] in ('get_desktop', 'getactivewindow') for call in calls)
    assert not (tmp_path / 'window-cycle-viewed.json').exists()
    print(None)


@pytest.mark.parametrize('ready', ['', 'not-a-timestamp', '2026-10-08T14:00:30+00:00',
                                  '2026-10-08T13:59:29+00:00'])
def test_missing_taskbar_state_does_not_rearm_historical_or_invalid_turns(tmp_path, monkeypatch, ready):
    """Follow the taskbar baseline when acknowledgements are missing.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    ready - absent, malformed, future or historical finish marker.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} ready={ready!r}')
    publish(tmp_path, monkeypatch, ready)
    calls = []
    assert invoke(calls) == 1
    assert all(call[1] in ('get_desktop', 'getactivewindow') for call in calls)
    print(None)


@pytest.mark.parametrize('ready', [RECENT, '2026-10-08T13:59:35+00:00', '2026-10-08T14:00:01+00:00'])
@pytest.mark.parametrize('previous', [None,
    dict(phase='RUNNING', unread=False, confirmed=True, completedAt=OLD),
    dict(phase='DONE', unread=False, completedAt=OLD)])
def test_new_confirmed_completion_is_selected_once(tmp_path, monkeypatch, previous, ready):
    """Select a recent confirmed finish and remember its stable identity.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    previous - missing, confirmed or legacy taskbar acknowledgement;
    ready - recent marker including the accepted age and future endpoints.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} previous={previous!r} ready={ready!r}')
    publish(tmp_path, monkeypatch, ready, previous)
    calls = []
    assert invoke(calls) == 0
    assert json.loads((tmp_path / 'window-cycle-viewed.json').read_text()) == {'session': live(ready)}
    payload = tmp_path / 'model_status_bar.json'
    data = json.loads(payload.read_text())
    data['providers'][0]['agents'][0]['last_worked_at'] = live('2026-10-08T14:00:00+00:00')
    payload.write_text(json.dumps(data))
    assert invoke(calls) == 1
    assert [call[-1] for call in calls if call[1] == 'windowactivate'] == ['101']
    print(None)


@pytest.mark.parametrize('phase', ['DONE', 'RUNNING'])
def test_saved_unread_finish_survives_age_and_phase_redraw(tmp_path, monkeypatch, phase):
    """Retain confirmed unread decisions beyond the initial baseline interval.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    phase - saved taskbar phase before the current DONE publication.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} phase={phase!r}')
    publish(tmp_path, monkeypatch, OLD, dict(phase=phase, unread=True, confirmed=True, completedAt=OLD))
    calls = []
    assert invoke(calls) == 0
    assert [call[-1] for call in calls if call[1] == 'windowactivate'] == ['101']
    assert json.loads((tmp_path / 'window-cycle-viewed.json').read_text()) == {'session': live(OLD)}
    print(None)


def test_later_confirmed_turn_rearms_cycle_ledger(tmp_path, monkeypatch):
    """Rearm only when a new confirmed turn replaces a locally viewed turn.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r}')
    publish(tmp_path, monkeypatch, OLD, dict(phase='DONE', unread=True, confirmed=True, completedAt=OLD))
    calls = []
    assert invoke(calls) == 0
    assert invoke(calls) == 1
    payload = tmp_path / 'model_status_bar.json'
    data = json.loads(payload.read_text())
    data['providers'][0]['agents'][0]['ready_completed_at'] = live(RECENT)
    payload.write_text(json.dumps(data))
    assert invoke(calls) == 0
    assert json.loads((tmp_path / 'window-cycle-viewed.json').read_text()) == {'session': live(RECENT)}
    assert [call[-1] for call in calls if call[1] == 'windowactivate'] == ['101', '101']
    print(None)


@pytest.mark.parametrize('identity', ['tmux_name', 'key'])
@pytest.mark.parametrize('unread', [True, False])
def test_completion_without_notes_id_uses_published_identity(tmp_path, monkeypatch, identity, unread):
    """Resolve note-free terminals through the publisher's fallback identity.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture;
    identity - tmux name or tracker key used when no Notes id exists;
    unread - taskbar completion decision that selection must preserve.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r} identity={identity!r} unread={unread!r}')
    window = publish(tmp_path, monkeypatch, OLD,
                     dict(phase='DONE', unread=unread, confirmed=True, completedAt=OLD))
    snapshot = tmp_path / 'agent_status_snapshot.json'
    data = json.loads(snapshot.read_text())
    row = data['entries'][0]
    row['note_id'] = ''
    if identity == 'key':
        row['tmux_name'] = ''
        payload = tmp_path / 'model_status_bar.json'
        agents = json.loads(payload.read_text())
        agents['providers'][0]['agents'][0]['tmux_name'] = ''
        payload.write_text(json.dumps(agents))
    snapshot.write_text(json.dumps(data))
    publish_window_index([IndexedWindow(row[identity], window.number, window.x11_id,
                                      window.desktop, window.x, window.y, window.width,
                                      window.height)], tmp_path / 'outline_window_index.json')
    calls = []
    assert invoke(calls) == (0 if unread else 1)
    assert [call[-1] for call in calls if call[1] == 'windowactivate'] == (['101'] if unread else [])
    assert invoke(calls) == 1
    assert [call[-1] for call in calls if call[1] == 'windowactivate'] == (['101'] if unread else [])
    print(None)


def test_notes_id_remains_primary_over_tmux_fallback(tmp_path, monkeypatch):
    """Preserve exact Notes identity when a terminal has an assigned note.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f'tmp_path={tmp_path!r} monkeypatch={monkeypatch!r}')
    window = publish(tmp_path, monkeypatch, OLD,
                     dict(phase='DONE', unread=True, confirmed=True, completedAt=OLD))
    publish_window_index([IndexedWindow('acc-test', window.number, window.x11_id,
                                      window.desktop, window.x, window.y, window.width,
                                      window.height)], tmp_path / 'outline_window_index.json')
    calls = []
    assert invoke(calls) == 1
    assert all(call[1] in ('get_desktop', 'getactivewindow') for call in calls)
    print(None)
