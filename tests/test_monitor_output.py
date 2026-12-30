"""Public monitor regressions for terminal traffic and stream restoration."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import os
import subprocess
import sys
import threading
import time

import pytest

import acc_logging_utils
import acc_native
from test_agent_tracker_runtime import load_tracker_module


@pytest.mark.parametrize('failed_scan', [False, True])
def test_monitor_keeps_bulk_traces_out_of_terminal(monkeypatch, capfd, failed_scan):
    """Keep the dashboard and errors visible without forwarding worker dumps.

    Parameters: monkeypatch - isolated runtime hooks; capfd - captured console;
        failed_scan - whether the scanner raises instead of completing its tick.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} capfd={capfd} failed_scan={failed_scan}')
    tracker = load_tracker_module()
    state = {'agents': {}, 'session_offsets': {'old-rollout': 123}}
    marker = 'PRIVATE-REPEATED-TRACE-' * 50000
    observations = []
    console = sys.stdout

    @contextmanager
    def background(state_reader, registry_reader, completion_text):
        """Exercise worker output inside the monitor's actual stream scope.

        Parameters: state_reader - state query; registry_reader - session query; completion_text - final speech resolver.
        Returns: context covering a joined diagnostic worker.
        """
        print(f'state_reader={state_reader} registry_reader={registry_reader} completion_text={completion_text}')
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
        os.write(1, marker.encode())
        subprocess.run([sys.executable, '-c', 'import sys; sys.stdout.write(sys.stdin.read())'],
                       input=marker, text=True, check=True, timeout=5)
        print(marker, file=sys.stderr)
        acc_logging_utils.report_failure('scanner-warning-still-visible')
        snapshot['session_offsets']['old-rollout'] = 456
        if failed_scan:
            raise RuntimeError('scan-failure')
        print(None)

    monkeypatch.setattr(tracker, 'RuntimeSourceGuard', lambda paths: object())
    monkeypatch.setattr(tracker, 'loaded_runtime_source_paths', lambda: [])
    monkeypatch.setattr(tracker, 'background_status_publisher', background)
    monkeypatch.setattr(tracker, "background_native_workers", lambda: nullcontext())
    changes = iter([False, True])
    monkeypatch.setattr(tracker, 'reexec_monitor_if_runtime_changed', lambda guard, **kwargs: next(changes))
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
    capfd.readouterr()
    if failed_scan:
        with pytest.raises(RuntimeError, match='scan-failure'):
            tracker.main(['monitor'])
    else:
        assert tracker.main(['monitor']) == 0
    captured = capfd.readouterr()
    assert marker not in captured.out
    assert len(captured.out) < 16384, len(captured.out)
    assert 'scanner-warning-still-visible' in captured.err
    assert marker not in captured.err
    assert state['session_offsets']['old-rollout'] == 456
    assert observations == ['worker-stopped']
    assert sys.stdout is console
    os.write(1, b'RESTORED-NATIVE-STDOUT\n')
    assert 'RESTORED-NATIVE-STDOUT' in capfd.readouterr().out
    if not failed_scan:
        assert 'Agent Command Center -' in captured.out
        assert 'Typing regression' in captured.out
        assert 'Prompt starts detected this tick: 2' in captured.out
        assert 'Shutdown armed: no' in captured.out
    print(None)


def test_monitor_reload_preserves_native_console(monkeypatch, capfd, tmp_path):
    """A replacement monitor must inherit the real console rather than null.

    Parameters: monkeypatch - isolated reload hooks; capfd - native stream capture;
        tmp_path - temporary installed-script path.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} capfd={capfd} tmp_path={tmp_path}')
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, 'append_log', lambda message: None)
    monkeypatch.setattr(tracker.os, 'execv', lambda *args: os.write(1, b'REPLACEMENT-CONSOLE\n'))
    guard = type('ChangedGuard', (), {'reload_required': lambda self: True})()
    capfd.readouterr()
    with tracker.monitor_console() as console:
        assert tracker.reexec_monitor_if_runtime_changed(
            guard, argv=['monitor'], script_path=tmp_path / 'tracker', output=console)
    assert 'REPLACEMENT-CONSOLE' in capfd.readouterr().out
    print(None)


def test_monitor_keeps_failures_visible_while_dropping_traces(monkeypatch, capfd, tmp_path):
    """Hide routine stderr traces but show log records and worker crashes.

    Parameters: monkeypatch - isolated log directory; capfd - native stream capture;
        tmp_path - temporary log directory.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} capfd={capfd} tmp_path={tmp_path}')
    tracker = load_tracker_module()
    monkeypatch.setattr(acc_logging_utils, 'log_directory', lambda: tmp_path)
    real_stderr, real_hook = sys.stderr, threading.excepthook

    plan = tmp_path / 'workflow.md'
    plan.write_text(
        '## Tasks\n| 3 | Write code | in_progress | Repair |\n'
        '## Microsteps\n| 1 | Write code | app/task | 3.2 | Repair | in_progress | - |\n',
        encoding='utf-8')
    read_plan = lambda: acc_native.call(None, 'workflow_payload', source=str(plan), now=1)

    def crash():
        """Fail like a broken monitor worker.

        Parameters: none.
        Returns: None.
        """
        print('parameters=none')
        raise ValueError('worker-crash-visible')

    capfd.readouterr()
    with tracker.monitor_console():
        print('routine-trace', file=sys.stderr)
        with ThreadPoolExecutor(max_workers=1) as publisher:
            assert publisher.submit(read_plan).result(timeout=5)['available']
        assert acc_native.call(None, 'scan_candidate', words=['sleep', '1'], home=str(tmp_path)) is None
        assert acc_native.call(None, 'activity_age', action='compact', seconds=180) == '3m'
        with pytest.raises(RuntimeError, match='native unknown_operation failed'):
            acc_native.call(None, 'unknown_operation')
        # Modules imported late create their logger while traces are dropped.
        acc_logging_utils.get_logger('monitor_output_late').warning('late-warning-visible')
        worker = threading.Thread(target=crash)
        worker.start()
        worker.join(timeout=2)
        os.write(2, b'child-stderr-visible\n')
    shown = capfd.readouterr().err
    assert 'routine-trace' not in shown
    assert 'request=<redacted>' not in shown and 'step=<workflow row>' not in shown
    assert 'plan::parse' not in shown
    assert 'words=<redacted command>' not in shown
    assert 'operation=<activity>' not in shown and 'seconds=180' not in shown
    assert read_plan()['available']
    assert 'plan::parse' in capfd.readouterr().err
    for expected in ('late-warning-visible', 'worker-crash-visible', 'child-stderr-visible'):
        assert expected in shown
    assert sys.stderr is real_stderr
    assert threading.excepthook is real_hook
    acc_logging_utils.report_failure('outside-monitor-visible')
    assert 'outside-monitor-visible' in capfd.readouterr().err
    print(None)


def test_native_workers_stop_before_the_monitor_replaces_itself(monkeypatch, tmp_path):
    """A re-executed monitor keeps its children, so the old workers must stop first.

    Parameters: monkeypatch - fake exec; tmp_path - directory with a stand-in worker.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} tmp_path={tmp_path}')
    tracker = load_tracker_module()
    worker = tmp_path / 'worker'
    worker.write_text('#!/bin/sh\necho $$ >> "$1"\nexec sleep 60\n', encoding='utf-8')
    worker.chmod(0o755)
    pids = tmp_path / 'pids'
    running = []

    def replace(executable, command):
        """Record which workers are left when the process is replaced.

        Parameters: executable - program; command - its arguments.
        Returns: None.
        """
        print(f'executable={executable} command={command}')
        running.extend(pid for pid in pids.read_text().split() if os.path.exists(f'/proc/{pid}'))
        print(None)

    monkeypatch.setattr(tracker, 'NATIVE_WORKERS', (('worker', str(pids)), ('missing',)))
    monkeypatch.setattr(tracker, 'worker_path', lambda name: tmp_path / name)
    monkeypatch.setattr(tracker, 'append_log', lambda message: None)
    monkeypatch.setattr(tracker.os, 'execv', replace)
    guard = type('Guard', (), {'reload_required': staticmethod(lambda: True)})()
    with tracker.background_native_workers():
        deadline = time.monotonic() + 5
        while not (pids.exists() and pids.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert tracker.reexec_monitor_if_runtime_changed(guard, argv=['monitor'], before_exec=tracker.stop_native_workers)
    assert pids.read_text().strip()
    assert running == []
    print(None)


def test_queue_display_order_counts_and_idle_state():
    """Preserve agent identities and track the first idle instant across polls.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    idle = dict(started_at="1", show_until="invalid")
    active = dict(started_at="2", active_started_at="4", active_turn=True)
    visible = dict(started_at="3", show_until="2099-01-01T00:00:00+00:00")
    state = dict(agents=dict(z=visible, a=active, x=idle),
                 qwen_queue=[{}, dict(status="held"), dict(status="running")])
    assert tracker.tracked_agents(state) == [idle, active, visible]
    shown = tracker.active_agents(state)
    assert shown == [visible, active]
    assert shown[1] is active
    assert tracker.queue_counts(state) == dict(queued=1, running=1, done=0, failed=0, cancelled=0, held=1)
    assert tracker.queue_counts(state, line=True) == "queued 1, running 1, done 0, failed 0, cancelled 0"
    assert tracker.has_active_or_queued_work(state)
    tracker.update_all_finished_announcement(state)
    assert state["all_done_since"] is None and not state["all_done_announced"]
    state["qwen_queue"].pop()
    assert not tracker.has_active_or_queued_work(state)
    tracker.update_all_finished_announcement(state)
    since = state["all_done_since"]
    assert since
    state["all_done_announced"] = True
    tracker.update_all_finished_announcement(state)
    assert state["all_done_since"] == since and state["all_done_announced"]
    print(None)
