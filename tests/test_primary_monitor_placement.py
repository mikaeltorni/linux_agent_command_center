"""Public launch regressions for an unassigned workspace monitor."""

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


@pytest.fixture
def gdbus(tmp_path, monkeypatch):
    """Replace `gdbus` with a program that prints a prepared reply.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: function taking the reply and exit status.
    """
    print(f"tmp_path={tmp_path}")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")

    def answer(reply, status=0):
        """Prepare the next reply.

        Parameters: reply - program output; status - exit status.
        Returns: None.
        """
        print(f"reply={reply} status={status}")
        (tmp_path / "reply").write_text(reply, encoding="utf-8")
        program = tmp_path / "gdbus"
        program.write_text(f'#!/bin/bash\ncat "{tmp_path}/reply"\nexit {status}\n', encoding="utf-8")
        program.chmod(0o755)
        print(None)

    print(answer)
    return answer


@pytest.mark.parametrize(('configured', 'expected'), [(None, 2), (3, 3), (1, 1)])
def test_default_monitor_uses_primary_unless_configured(gdbus, configured, expected):
    """Prefer explicit placement, otherwise use the desktop's primary monitor.

    Parameters: gdbus - reply setter; configured - optional workspace monitor; expected - required monitor.
    Returns: None.
    """
    print(f"configured={configured} expected={expected}")
    gdbus(DISPLAY_STATE)
    assert placement.default_placement_monitor(configured) == expected
    print(None)


@pytest.mark.parametrize(('reply', 'status'), [
    ('', 0), ('broken', 0), (DISPLAY_STATE, 1), (DISPLAY_STATE.replace('true', 'false'), 0),
    ('[' + ', '.join("(0, 0, 1.0, 0, false, [('DP', '', '', '')], {})" for _ in range(6))
     + ", (0, 0, 1.0, 0, true, [('DP', '', '', '')], {})]", 0),
])
def test_unavailable_primary_does_not_guess(gdbus, reply, status):
    """Keep the monitor unchanged when the primary is unknown or out of range.

    Parameters: gdbus - reply setter; reply - display state; status - exit status.
    Returns: None.
    """
    print(f"reply={reply} status={status}")
    gdbus(reply, status)
    assert placement.default_placement_monitor(None) is None
    print(None)


@pytest.mark.parametrize('mode', ['spawn', 'inplace'])
@pytest.mark.parametrize('monitor,expected', [(None, 2), (3, 3)])
def test_launch_workspace_five_uses_intended_monitor(gdbus, monkeypatch, mode, monitor, expected):
    """Route future WS5 launches to the primary while retaining explicit pins.

    Parameters: gdbus - reply setter; monkeypatch - isolated collaborators; mode - public launch path;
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
    gdbus(DISPLAY_STATE)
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
