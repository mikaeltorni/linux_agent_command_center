"""Public monitor regressions for terminal traffic and stream restoration."""

from contextlib import contextmanager, nullcontext
import sys
import threading

import pytest

from test_agent_tracker_runtime import load_tracker_module


@pytest.mark.parametrize('failed_scan', [False, True])
def test_monitor_keeps_bulk_traces_out_of_terminal(monkeypatch, capsys, failed_scan):
    """Keep the dashboard and errors visible without forwarding worker dumps.

    Parameters: monkeypatch - isolated runtime hooks; capsys - captured console;
        failed_scan - whether the scanner raises instead of completing its tick.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} capsys={capsys} failed_scan={failed_scan}')
    tracker = load_tracker_module()
    state = {'agents': {}, 'session_offsets': {'old-rollout': 123}}
    marker = 'PRIVATE-REPEATED-TRACE-' * 50000
    observations = []
    console = sys.stdout

    @contextmanager
    def background(state_reader, registry_reader):
        """Exercise worker output inside the monitor's actual stream scope.

        Parameters: state_reader - state query; registry_reader - session query.
        Returns: context covering a joined diagnostic worker.
        """
        print(f'state_reader={state_reader} registry_reader={registry_reader}')
        worker = threading.Thread(target=lambda: print(marker))
        worker.start()
        worker.join(timeout=2)
        assert not worker.is_alive()
        try:
            yield
        finally:
            observations.append('worker-stopped')
        print(None)

    def scan(snapshot):
        """Emit a realistic large trace and retain ordinary scanner effects.

        Parameters: snapshot - isolated mutable tracker state.
        Returns: None.
        """
        print(f'snapshot={snapshot}')
        print(marker)
        print('scanner-warning-still-visible', file=sys.stderr)
        snapshot['session_offsets']['old-rollout'] = 456
        if failed_scan:
            raise RuntimeError('scan-failure')
        print(None)

    monkeypatch.setattr(tracker, 'RuntimeSourceGuard', lambda paths: object())
    monkeypatch.setattr(tracker, 'loaded_runtime_source_paths', lambda: [])
    monkeypatch.setattr(tracker, 'background_status_publisher', background)
    changes = iter([False, True])
    monkeypatch.setattr(tracker, 'reexec_monitor_if_runtime_changed', lambda guard: next(changes))
    monkeypatch.setattr(tracker, 'locked_state', lambda: nullcontext(state))
    monkeypatch.setattr(tracker, 'scan_live_agents', scan)
    for name in ('clean_stale_agents', 'clean_stale_queue_items',
                 'mark_running_queue_done', 'update_all_finished_announcement',
                 'update_lmstudio_process_state', 'stop_rate_limited_turns',
                 'process_pending_qwen_interrupts'):
        monkeypatch.setattr(tracker, name, lambda snapshot: None)
    monkeypatch.setattr(tracker, 'watch_session_logs_once', lambda snapshot: 2)
    monkeypatch.setattr(tracker, 'list_sessions', lambda: [])
    monkeypatch.setattr(tracker, 'announce_rate_limits_once', lambda *args: None)
    monkeypatch.setattr(tracker, 'update_stopped_agents_from_panes', lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, '_maybe_rescan_live_titles', lambda snapshot: 0)
    monkeypatch.setattr(tracker, 'active_agents', lambda snapshot: [
        {'kind': 'codex', 'pid': 123, 'project_name': 'Typing regression',
         'project_path': '/tmp/typing-regression', 'label': 'Coding'}])
    monkeypatch.setattr(tracker.time, 'sleep', lambda seconds: None)
    capsys.readouterr()
    if failed_scan:
        with pytest.raises(RuntimeError, match='scan-failure'):
            tracker.main(['monitor'])
    else:
        assert tracker.main(['monitor']) == 0
    captured = capsys.readouterr()
    assert marker not in captured.out
    assert len(captured.out) < 16384, len(captured.out)
    assert 'scanner-warning-still-visible' in captured.err
    assert state['session_offsets']['old-rollout'] == 456
    assert observations == ['worker-stopped']
    assert sys.stdout is console
    if not failed_scan:
        assert 'Agent Command Center -' in captured.out
        assert 'Typing regression' in captured.out
        assert 'Prompt starts detected this tick: 2' in captured.out
        assert 'Shutdown armed: no' in captured.out
    print(None)
