"""Public lifecycle checks for slow or failing optional token history scans."""

import json
import threading
from datetime import datetime, timezone

import pytest
import harness_rate_worker
import acc_model_status_bar as model
import agent_status_publisher as publisher


@pytest.mark.parametrize('collector_fails', [False, True])
def test_native_start_updates_menu_while_usage_scan_is_blocked(tmp_path, monkeypatch, collector_fails):
    """Publish a new task clock before an optional history scan completes.

    Parameters: tmp_path - isolated state directory; monkeypatch - dependency
        isolation; collector_fails - whether the released collector raises.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} collector_fails={collector_fails}")
    entered = threading.Event()
    release = threading.Event()
    updated = threading.Event()
    finished = threading.Event()
    collector_finished = threading.Event()
    pane = ["• Working (10s • esc to interrupt)\n› Ask Codex to do anything\n"]
    activity = {}
    agent = {'token': 'style', 'kind': 'codex', 'feature_key': 'feature',
             'active_turn': False, 'phrase_automation_note_id': 'note'}
    state = {'agents': {'style': agent}}
    rows = [{'id': 'style', 'tmux_name': 'acc-style', 'kind': 'codex',
             'summary': 'Codebase style fixes', 'project_path': str(tmp_path),
             'launch_env': {'ACC_FEATURE_KEY': 'feature'}}]
    destination = tmp_path / model.PAYLOAD_FILENAME
    destination.write_text(json.dumps({'providers': [{'agents': [{'phase': 'DONE'}]}]}))
    original = publisher.publish_agent_status_tick

    def collect(home=None, now=None, state_dir=None):
        """Hold the optional history scan without touching real CLI histories.

        Parameters: home - history root; now - reference time; state_dir - state root.
        Returns: isolated token rate rows unless a simulated error is requested.
        """
        print(f"home={home} now={now} state_dir={state_dir}")
        entered.set()
        assert release.wait(4), 'test did not release history collector'
        collector_finished.set()
        if collector_fails:
            raise OSError('history temporarily unavailable')
        result = [{'kind': 'codex', 'label': 'Codex', 'tokens_per_second': 2,
                   'tokens_per_minute': 120, 'tokens_per_hour': 120}]
        print(result)
        return result

    def publish(received_state, received_rows, **options):
        """Use the real publisher with GUI, clocks and filesystem effects isolated.

        Parameters: received_state - fixture tracker; received_rows - fixture registry;
            options - optional rate cache supplied by the background worker.
        Returns: the real lifecycle snapshot written by this tick.
        """
        print(f"received_state={object.__repr__(received_state)} received_rows={object.__repr__(received_rows)} options={options}")
        result = original(received_state, received_rows, state_dir=tmp_path,
                          capture_pane=lambda _: pane[0],
                          tmux_has_session=lambda _: True, apply_outlines=False,
                          activity_state=activity, rate_limit_status={}, **options)
        current = json.loads(destination.read_text())['providers'][0]['agents'][0]
        if current['phase'] == 'RUNNING':
            updated.set()
        elif agent.get('active_completed_at') and current['phase'] == 'DONE':
            finished.set()
        print(result)
        return result

    monkeypatch.setattr(harness_rate_worker, 'relay_rates', lambda stop, state: state.update(rows=collect()))
    monkeypatch.setattr(publisher, 'publish_agent_status_tick', publish)
    monkeypatch.setattr(publisher, 'default_state_dir', lambda: tmp_path)
    monkeypatch.setattr(publisher.TaskTimeHistory, 'backfill', lambda *_args, **_kwargs: 0)
    try:
        with publisher.background_status_publisher(lambda: state, lambda: rows):
            assert entered.wait(1), 'optional collector never started'
            started = datetime.now(timezone.utc).isoformat()
            agent.update(active_turn=True, active_turn_id='new-turn', active_started_at=started)
            assert updated.wait(1), 'menu remained DONE until the token scan finished'
            row = json.loads(destination.read_text())['providers'][0]['agents'][0]
            assert row['active_turn'] is True
            assert row['run_started_at'] == started
            assert row['ready_completed_at'] == ''
            assert model.format_agent_phase_label(row) != 'DONE'
            release.set()
            assert collector_finished.wait(1), 'optional collector did not settle'
            ended = datetime.now(timezone.utc).isoformat()
            agent.update(active_turn=False, active_turn_id='', active_completed_at=ended)
            pane[0] = '› Ask Codex to do anything\n'
            assert finished.wait(1), 'completion stopped publishing after the collector settled'
            completed = json.loads(destination.read_text())['providers'][0]['agents'][0]
            assert completed['active_turn'] is False
            assert model.format_agent_phase_label(completed) == 'DONE'
    finally:
        release.set()
    print(None)


def test_supplied_rate_cache_bypasses_history_collection(tmp_path, monkeypatch):
    """Keep standalone publication compatible while cached rates avoid scans.

    Parameters: tmp_path - isolated payload destination; monkeypatch - scanner isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")

    def forbidden(home=None, now=None, state_dir=None):
        """Reject accidental synchronous scanning in the cached-rate path.

        Parameters: home - history root; now - reference time; state_dir - state root.
        Returns: None; always raises on an unwanted scan.
        """
        print(f"home={home} now={now} state_dir={state_dir}")
        raise AssertionError('cached lifecycle tick scanned token history')

    monkeypatch.setattr(model, 'build_published_harness_rates', forbidden)
    rates = [{'kind': 'codex', 'tokens_per_second': 1, 'tokens_per_minute': 60,
              'tokens_per_hour': 60}]
    payload = model.publish_model_status([], [], state_dir=tmp_path, harness_rates=rates)
    assert payload['harness_rates'] == rates
    assert json.loads((tmp_path / model.PAYLOAD_FILENAME).read_text())['harness_rates'] == rates
    print(None)
