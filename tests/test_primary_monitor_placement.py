"""Public launch regressions for an unassigned workspace monitor."""

import subprocess
from types import SimpleNamespace

import pytest

import acc_workspace_placement as placement
import tracker_sessions

# Logical-monitor order matches GNOME's MoveToMonitorN numbering, even when
# xrandr --listmonitors puts the primary output first.
DISPLAY_STATE = """(uint32 16, [], [
(0, 0, 1.0, uint32 0, false, [('DP-0', 'GSM', 'Top', '1')], @a{sv} {}),
(0, 2160, 1.0, 0, true, [('DP-4', 'SAM', 'Main', '2')], {}),
(3840, 1544, 1.0, 3, false, [('HDMI-0', 'SAM', 'Side', '3')], {})], {})"""


@pytest.mark.parametrize('configured,expected', [(None, 2), (3, 3), (1, 1)])
def test_default_monitor_uses_primary_unless_configured(configured, expected):
    """Prefer explicit placement, otherwise use the desktop's primary display.

    Parameters: configured - optional workspace monitor; expected - required monitor.
    Returns: None.
    """
    print(f'configured={configured} expected={expected}')
    commands = []
    result = placement.default_placement_monitor(
        configured, which=lambda name: f'/usr/bin/{name}',
        run=lambda argv, **kw: commands.append(argv) or subprocess.CompletedProcess(argv, 0, DISPLAY_STATE, ''),
    )
    assert result == expected
    if configured is not None:
        assert commands == []
    else:
        assert len(commands) == 1
        assert commands[0][-1] == 'org.gnome.Mutter.DisplayConfig.GetCurrentState'
    print(None)


@pytest.mark.parametrize('payload,status', [('', 0), ('broken', 0), (DISPLAY_STATE, 1),
    (DISPLAY_STATE.replace('true', 'false'), 0),
    ('(uint32 16, [], [' + ', '.join("(0, 0, 1.0, 0, false, [('DP', '', '', '')], {})" for _ in range(6)) + ", (0, 0, 1.0, 0, true, [('DP', '', '', '')], {})], {})", 0),
])
def test_unavailable_primary_does_not_guess(payload, status):
    """Keep monitor placement unchanged when the primary is unresolvable.

    Parameters: payload - unavailable or invalid display state; status - probe exit code.
    Returns: None.
    """
    print(f'payload={payload} status={status}')
    assert placement.default_placement_monitor(None,
        which=lambda name: f'/usr/bin/{name}',
        run=lambda argv, **kw: subprocess.CompletedProcess(argv, status, payload, ''),
    ) is None
    print(None)


@pytest.mark.parametrize('failure', [OSError('no session bus'), subprocess.TimeoutExpired('gdbus', 3)])
def test_failed_probe_preserves_launch(failure):
    """Treat display probing failures as optional placement failures.

    Parameters: failure - expected subprocess failure.
    Returns: None.
    """
    print(f'failure={failure}')

    def fail(argv, **kwargs):
        """Raise the configured probe failure.

        Parameters: argv - probe command; kwargs - subprocess options.
        Returns: None (raises the simulated failure).
        """
        print(f'argv={argv} kwargs={kwargs}')
        raise failure

    assert placement.default_placement_monitor(None, which=lambda name: name, run=fail) is None
    assert placement.default_placement_monitor(None, which=lambda name: None, run=fail) is None
    print(None)


@pytest.mark.parametrize('mode', ['spawn', 'inplace'])
@pytest.mark.parametrize('monitor,expected', [(None, 2), (3, 3)])
def test_launch_workspace_five_uses_intended_monitor(monkeypatch, mode, monitor, expected):
    """Route future WS5 launches to the primary while retaining explicit pins.

    Parameters: monkeypatch - isolated collaborators; mode - public launch path;
        monitor - saved optional monitor; expected - required target monitor.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} mode={mode} monitor={monitor} expected={expected}')
    calls = []
    monkeypatch.setattr(tracker_sessions, 'ensure_gui_session_env', lambda: None)
    monkeypatch.setattr(tracker_sessions, 'ensure_provider_window_icon', lambda kind: '')
    monkeypatch.setattr(tracker_sessions, 'current_window_id', lambda: '123')
    monkeypatch.setattr(tracker_sessions, 'resolve_project_placement',
        lambda path, **kw: placement.ProjectPlacement(workspace=5, monitor=monitor, tile='left'))
    monkeypatch.setattr(tracker_sessions.shutil, 'which',
        lambda name: f'/usr/bin/{name}' if name in ('kitty', 'gdbus') else None)
    monkeypatch.setattr(tracker_sessions.subprocess, 'run',
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, DISPLAY_STATE, ''))
    monkeypatch.setattr(tracker_sessions.subprocess, 'Popen', lambda *a, **kw: SimpleNamespace(pid=731))
    monkeypatch.setattr(tracker_sessions, 'schedule_terminal_placement', lambda target, **kw: calls.append((target, kw)))
    monkeypatch.setattr(tracker_sessions, 'schedule_window_placement', lambda target, **kw: calls.append((target, kw)))
    for _ in range(2):
        calls.clear()
        if mode == 'spawn':
            assert tracker_sessions.spawn_terminal_with_command('exec tmux attach -t test', project_path='/repo') == 0
            target = 731
        else:
            assert tracker_sessions.place_current_window_for_project('/repo') is None
            target = '123'
        assert calls == [(target, {'workspace': 5, 'monitor': expected, 'tile': 'left'})]
    print(None)
