"""Remember actual session displays through polling and public reopen paths."""

import json
import subprocess
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import acc_session_monitors as monitors
import acc_workspace_placement as placement
import tracker_sessions as sessions


def display_state(order=('DP-0', 'DP-4'), scale=1, transform=0, layout_mode=2):
    """Build an independent Mutter display fixture.

    Parameters: order - logical connector order; scale - display scale; transform - rotation; layout_mode - logical or physical coordinates.
    Returns: an unpacked GetCurrentState response.
    """
    print(f'order={order} scale={scale} transform={transform} layout_mode={layout_mode}')
    physical = [( (name, 'Vendor', name, 'serial-' + name),
        [('mode', 1920, 1080, 60.0, 1.0, [1.0], {'is-current': True})], {}) for name in ('DP-0', 'DP-4')]
    logical = [(0 if name == 'DP-0' else 1920, 0, scale, transform, name == 'DP-0',
        [(name, 'Vendor', name, 'serial-' + name)], {}) for name in order]
    result = (1, physical, logical, {'layout-mode': layout_mode})
    print(result)
    return result


def seed_session(root, session_id='one'):
    """Create an isolated recorded session through the public registry API.

    Parameters: root - temporary state directory; session_id - fixture identity.
    Returns: the created registry entry.
    """
    print(f'root={root} session_id={session_id}')
    result = sessions.record_session(kind='codex', project_path='/repo', project_name='repo',
        summary='Remember display', tmux_name='acc-' + session_id, session_id=session_id, root=root)
    with sessions.locked_registry(root) as data:
        data['sessions'][session_id]['last_opened_at'] = '2020-01-01T00:00:00+00:00'
    print(result)
    return result


def poll(root):
    """Run the tracker’s existing public session rescan.

    Parameters: root - temporary state directory.
    Returns: the title update count.
    """
    print(f'root={root}')
    result = sessions.rescan_live_session_titles(root=root, is_live=lambda name: True,
        read_title=lambda name: 'Remember display', write_title=lambda *args: None,
        compose_title=lambda entry: 'Remember display')
    print(result)
    return result


@pytest.fixture
def desktop(monkeypatch):
    """Mock display reads and terminal effects without touching desktop windows.

    Parameters: monkeypatch - pytest isolated patch fixture.
    Returns: mutable geometry, display state and placement observations.
    """
    print(f'monkeypatch={monkeypatch}')
    state = {'layout': display_state(), 'geometry': 'X=2000\nY=20\nWIDTH=800\nHEIGHT=600\n', 'calls': []}
    monkeypatch.setattr(monitors, 'query_display_state', lambda: state['layout'])
    monkeypatch.setattr(monitors.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(monitors.subprocess, 'run', lambda argv, **kw:
        subprocess.CompletedProcess(argv, 0, state['geometry'], ''))
    monkeypatch.setattr(sessions, '_tmux_clients_for_session', lambda name: [(1234, '/dev/pts/test')])
    monkeypatch.setattr(sessions, '_tmux_client_sessions', lambda: {'acc-one': [(1234, '/dev/pts/test')], 'acc-two': [(1234, '/dev/pts/test')]})
    monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {'WINDOWID': '321'})
    monkeypatch.setattr(sessions, 'ensure_gui_session_env', lambda: None)
    monkeypatch.setattr(sessions, 'resolve_project_placement', lambda *a, **kw:
        placement.ProjectPlacement(workspace=5, monitor=1, tile='left'))
    monkeypatch.setattr(sessions, 'default_placement_monitor', lambda configured: configured or 1)
    monkeypatch.setattr(sessions, 'ensure_provider_window_icon', lambda kind: '')
    monkeypatch.setattr(sessions, '_foreground_terminal_exited', lambda *a: False)
    monkeypatch.setattr(sessions.subprocess, 'Popen', lambda *a, **kw: SimpleNamespace(pid=9876))
    monkeypatch.setattr(sessions, 'schedule_terminal_placement', lambda target, **kw: state['calls'].append((target, kw)))
    monkeypatch.setattr(sessions, 'place_terminal_process', lambda target, **kw: state['calls'].append((target, kw)))
    monkeypatch.setattr(sessions, 'schedule_window_placement', lambda target, **kw: state['calls'].append((target, kw)))
    monkeypatch.setattr(sessions, 'current_window_id', lambda: '654')
    monkeypatch.setattr(sessions, 'spawn_detached_title_reassert', lambda *a, **kw: None)
    monkeypatch.setattr(sessions, 'session_window_title', lambda entry: 'Remember display')
    print(state)
    return state


@pytest.mark.parametrize('mode', ['new', 'current'])
def test_poll_saves_and_reopen_restores_monitor(tmp_path, monkeypatch, desktop, mode):
    """Persist each terminal’s last display across a new registry read and reopen.

    Parameters: tmp_path - isolated state; monkeypatch - effect isolation; desktop - mocked desktop; mode - reopen path.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} mode={mode}')
    seed_session(tmp_path)
    poll(tmp_path)
    entry = sessions.get_session('one', root=tmp_path)
    assert entry['terminal_monitor']['connector'] == 'DP-4'
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    monkeypatch.setattr(sessions, 'attach_tmux_session', lambda *a, **kw: 0)
    if mode == 'new':
        assert sessions.attach_session_in_new_terminal('one', root=tmp_path) == 0
        target = 9876
    else:
        assert sessions.attach_session('one', root=tmp_path) == 0
        target = '654'
    assert desktop['calls'] == [(target, {'workspace': 5, 'monitor': 2, 'tile': 'left'})]
    # A user move replaces the previous preference without touching project pins.
    desktop['geometry'] = 'X=10\nY=20\nWIDTH=800\nHEIGHT=600\n'
    with sessions.locked_registry(tmp_path) as data:
        data['sessions']['one']['last_opened_at'] = '2020-01-01T00:00:00+00:00'
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor']['connector'] == 'DP-0'
    print(None)


def test_reordered_displays_follow_identity(tmp_path, monkeypatch, desktop):
    """Resolve the saved physical display after GNOME renumbers the layout.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated reopen; desktop - fake display state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path)
    poll(tmp_path)
    desktop['layout'] = display_state(('DP-4', 'DP-0'))
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    assert desktop['calls'][0][1]['monitor'] == 1
    print(None)


@pytest.mark.parametrize('geometry', ['', 'junk', 'X=20\nY=20\nWIDTH=0\nHEIGHT=0\n', 'X=9000\nY=9000\nWIDTH=20\nHEIGHT=20\n'])
def test_failed_observation_keeps_saved_display(tmp_path, desktop, geometry):
    """Unavailable or off-screen window reads leave the last good preference intact.

    Parameters: tmp_path - isolated registry; desktop - fake desktop; geometry - invalid observation.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} desktop={desktop} geometry={geometry}')
    seed_session(tmp_path)
    poll(tmp_path)
    expected = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    desktop['geometry'] = geometry
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor'] == expected
    print(None)


def test_standby_collapse_keeps_saved_display(tmp_path, monkeypatch, desktop):
    """Keep the preference while its display is absent, then follow real moves again.

    Parameters: tmp_path - isolated registry; monkeypatch - fake environment; desktop - fake desktop.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}")
    seed_session(tmp_path)
    poll(tmp_path)
    assert sessions.get_session("one", root=tmp_path)["terminal_monitor"]["connector"] == "DP-4"
    desktop["layout"] = display_state(("DP-0",))
    desktop["geometry"] = "X=10\nY=20\nWIDTH=800\nHEIGHT=600\n"
    poll(tmp_path)
    assert sessions.get_session("one", root=tmp_path)["terminal_monitor"]["connector"] == "DP-4"
    desktop["layout"] = display_state()
    poll(tmp_path)
    assert sessions.get_session("one", root=tmp_path)["terminal_monitor"]["connector"] == "DP-0"
    print(None)


@pytest.mark.parametrize("age,connector", [(0, "DP-4"), (3600, "DP-0")])
def test_pending_window_recovery_keeps_saved_display(tmp_path, monkeypatch, desktop, age, connector):
    """Ignore displaced windows until recovery ends, but not after an abandoned recovery.

    Parameters: tmp_path - isolated registry; monkeypatch - fake environment; desktop - fake desktop; age - recovery file age; connector - expected display.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} age={age} connector={connector}")
    seed_session(tmp_path)
    poll(tmp_path)
    recovery = tmp_path / "afk-window-recovery.json"
    recovery.write_text("{}")
    written = recovery.stat().st_mtime - age
    os.utime(recovery, (written, written))
    desktop["geometry"] = "X=10\nY=20\nWIDTH=800\nHEIGHT=600\n"
    poll(tmp_path)
    assert sessions.get_session("one", root=tmp_path)["terminal_monitor"]["connector"] == connector
    print(None)


def test_recent_reopen_does_not_overwrite_saved_display(tmp_path, desktop):
    """Wait for detached launch placement to settle before saving observations.

    Parameters: tmp_path - isolated registry; desktop - fake desktop.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} desktop={desktop}')
    seed_session(tmp_path)
    poll(tmp_path)
    expected = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    sessions.touch_last_opened('one', root=tmp_path)
    desktop['geometry'] = 'X=10\nY=20\nWIDTH=800\nHEIGHT=600\n'
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor'] == expected
    print(None)


def test_missing_display_falls_back_and_keeps_preference(tmp_path, monkeypatch, desktop):
    """Disconnected saved displays use ordinary placement without clearing memory.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated reopen; desktop - fake desktop.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path)
    poll(tmp_path)
    expected = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    desktop['layout'] = display_state(('DP-0',))
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path) == 0
    assert desktop['calls'][0][1]['monitor'] == 1
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor'] == expected
    print(None)


@pytest.mark.parametrize('scale,transform,layout_mode,size', [(2, 0, 1, (960, 540)), (2, 0, 2, (1920, 1080)), (1, 3, 2, (1080, 1920))])
def test_scaled_rotated_display_geometry(scale, transform, layout_mode, size):
    """Read physical or logical geometry using Mutter’s scale and transform.

    Parameters: scale - scale factor; transform - rotation; layout_mode - coordinate mode; size - required dimensions.
    Returns: None.
    """
    print(f'scale={scale} transform={transform} layout_mode={layout_mode} size={size}')
    layout = monitors.parse_monitor_layout(display_state(scale=scale, transform=transform, layout_mode=layout_mode))
    assert (layout[0]['width'], layout[0]['height']) == size
    print(None)


def test_session_help_documents_monitor_memory():
    """Keep public session help aligned with automatic monitor restoration.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    from pathlib import Path
    import sys
    tracker = Path(__file__).resolve().parents[1] / 'scripts/codex-agent-tracker'
    result = subprocess.run([sys.executable, str(tracker), 'help', 'sessions'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'reopened terminals return to their last connected monitor' in ' '.join(result.stdout.split())
    print(None)


@pytest.mark.parametrize('failure', ['detached', 'gone', 'probe', 'layout'])
def test_unavailable_client_keeps_saved_monitor(tmp_path, monkeypatch, desktop, failure):
    """Retain the last display when the terminal or desktop stops responding.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated probes; desktop - fake desktop; failure - unavailable surface.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} failure={failure}')
    seed_session(tmp_path)
    poll(tmp_path)
    expected = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    if failure == 'detached':
        monkeypatch.setattr(sessions, '_tmux_client_sessions', lambda: {})
    elif failure == 'gone':
        monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {})
    elif failure == 'layout':
        desktop['layout'] = None
    else:
        monkeypatch.setattr(monitors.subprocess, 'run', lambda argv, **kw: subprocess.CompletedProcess(argv, 1, '', 'gone'))
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor'] == expected
    print(None)


def test_saved_display_survives_port_change(tmp_path, monkeypatch, desktop):
    """Identify a uniquely known panel after its connector name changes.

    Parameters: tmp_path - isolated registry; monkeypatch - display patches; desktop - fake display state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path)
    poll(tmp_path)
    saved = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    layout = monitors.parse_monitor_layout(desktop['layout'])
    layout[1]['connector'] = 'HDMI-1'
    monkeypatch.setattr(monitors, 'read_monitor_layout', lambda: layout)
    assert monitors.saved_monitor_target(saved) == 2
    print(None)


def test_two_sessions_remember_their_own_display(tmp_path, monkeypatch, desktop):
    """Keep display preferences attached to session identity rather than project.

    Parameters: tmp_path - isolated registry; monkeypatch - per-client geometry; desktop - fake display state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path, 'one')
    seed_session(tmp_path, 'two')
    monkeypatch.setattr(sessions, '_tmux_client_sessions', lambda: {'acc-one': [(1, '')], 'acc-two': [(2, '')]})
    monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {'WINDOWID': str(pid)})
    monkeypatch.setattr(monitors.subprocess, 'run', lambda argv, **kw: subprocess.CompletedProcess(argv, 0,
        'X=20\nY=20\nWIDTH=800\nHEIGHT=600\n' if argv[-1] == '1' else desktop['geometry'], ''))
    for _ in range(2):
        poll(tmp_path)
        assert sessions.get_session('one', root=tmp_path)['terminal_monitor']['connector'] == 'DP-0'
        assert sessions.get_session('two', root=tmp_path)['terminal_monitor']['connector'] == 'DP-4'
    print(None)


@pytest.mark.parametrize('saved', [None, {}, 2, 'DP-0', {'connector': 'DP-0'}, {'connector': 'DP-0', 'vendor': True, 'product': 'Panel'}])
def test_invalid_saved_monitor_uses_fallback(saved):
    """Reject malformed saved metadata without preventing a session reopen.

    Parameters: saved - invalid historical preference.
    Returns: None.
    """
    print(f'saved={saved}')
    assert monitors.saved_monitor_target(saved) is None
    print(None)


def test_clean_home_installs_monitor_module_idempotently(tmp_path):
    """Install session support twice with desktop effects mocked into a clean home.

    Parameters: tmp_path - fresh temporary target home.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    script = r'''
set -eu
# Execute a target command locally. Parameters: argv - command. Returns: status.
run_as_target() { printf 'argv=%s\n' "$*" >&2; "$@"; printf '0\n' >&2; }
# Report install progress. Parameters: message - progress text. Returns: success.
msg() { printf 'message=%s\n0\n' "$*" >&2; }
# Mock desktop reload. Parameters: none. Returns: success.
reload_systemd_daemon() { printf 'parameters=none\n0\n' >&2; }
# Mock service enablement. Parameters: unit - service name. Returns: success.
enable_systemd_service() { printf 'unit=%s\n0\n' "$1" >&2; }
# Mock hotkey registration. Parameters: argv - registration fields. Returns: success.
acc_hotkey_register() { printf 'argv=%s\n0\n' "$*" >&2; }
ACC_HOTKEYS_GSETTINGS_SCHEMA=org.gnome.settings-daemon.plugins.media-keys
TARGET_HOME="$1"
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/agent_sessions.sh"
configure_agent_sessions
configure_agent_sessions
'''
    result = subprocess.run(['bash', '-c', script, 'install-test', str(tmp_path), str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    for name in ('acc_session_monitors.py', 'tracker_sessions.py', 'acc_workspace_placement.py'):
        assert (tmp_path / '.local/bin' / name).read_bytes() == (root / 'scripts' / name).read_bytes()
    print(None)


@pytest.mark.parametrize("runtime", ("linked-venv", "other-python", "system"))
def test_saved_monitor_resolves_from_provider_venv(tmp_path, monkeypatch, runtime):
    """Resolve a monitor from another Python environment without retrying the system probe.

    Parameters: tmp_path - isolated runtime paths; monkeypatch - Python and display probe substitutes;
        runtime - provider virtual environment, separate interpreter, or system interpreter.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} runtime={runtime}')
    import json
    import sys
    calls = []
    system_python = Path('/usr/bin/python3')
    executable = tmp_path / 'python3'
    if runtime == "linked-venv":
        executable.symlink_to(system_python)
    elif runtime == "other-python":
        executable.touch()
    else:
        executable = system_python
    monkeypatch.setattr(sys, 'executable', str(executable))
    monkeypatch.setattr(sys, 'base_prefix', '/usr')
    monkeypatch.setattr(sys, 'prefix', str(tmp_path) if runtime == 'linked-venv' else '/usr')
    monkeypatch.setitem(sys.modules, 'gi', None)
    # An earlier test may have loaded the real bindings already.
    monkeypatch.setitem(sys.modules, 'gi.repository', None)
    monkeypatch.setattr(monitors.subprocess, 'run', lambda argv, **kw:
        calls.append(argv) or subprocess.CompletedProcess(argv, 0, json.dumps(display_state()), ''))
    target = monitors.saved_monitor_target({'connector': 'DP-4', 'vendor': 'Vendor',
        'product': 'DP-4', 'serial': 'serial-DP-4'})
    if runtime == 'system':
        assert target is None and not calls
    else:
        assert target == 2
        assert calls and calls[0][0] == '/usr/bin/python3'
    print(None)


def test_outline_positions_persist_same_display_as_monitor_group(tmp_path, monkeypatch, desktop):
    """Save live published geometry even when a tmux client has no WINDOWID.

    Parameters: tmp_path - isolated registry; monkeypatch - client environment; desktop - fake display state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    from window_index_files import IndexedWindow, publish_window_index
    seed_session(tmp_path)
    monkeypatch.setenv('ACC_TRACKER_STATE_DIR', str(tmp_path))
    monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {})
    rows = [IndexedWindow('acc-one', 1, 321, 4, 2000, 20, 800, 600, monitor=1)]
    assert publish_window_index(rows, path=tmp_path / 'outline_window_index.json')
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor']['connector'] == 'DP-4'
    rows = [IndexedWindow('acc-one', 1, 321, 4, 20, 20, 800, 600, monitor=0)]
    assert publish_window_index(rows, path=tmp_path / 'outline_window_index.json')
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor']['connector'] == 'DP-0'
    print(None)


@pytest.mark.parametrize('argv', [[], ['--unknown'], ['--display-state', 'extra']])
def test_private_display_probe_rejects_malformed_forms(monkeypatch, argv):
    """Reject malformed private query forms without probing the desktop.

    Parameters: monkeypatch - isolated native probe; argv - rejected command arguments.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} argv={argv}')
    calls = []
    monkeypatch.setattr(monitors, 'query_native_display_state', lambda: calls.append(1))
    with pytest.raises(SystemExit) as error:
        monitors.main(argv)
    assert error.value.code == 2 and calls == []
    print(None)


def test_private_display_probe_emits_only_json(monkeypatch, capsys):
    """Keep the provider-venv bridge machine-readable while tracing to stderr.

    Parameters: monkeypatch - isolated native probe; capsys - output capture fixture.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} capsys={capsys}')
    import json
    state = display_state()
    monkeypatch.setattr(monitors, 'query_native_display_state', lambda: state)
    capsys.readouterr()
    assert monitors.main(['--display-state']) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(state))
    print(None)


def test_previous_boot_index_cannot_replace_saved_display(tmp_path, monkeypatch, desktop):
    """Ignore stale published geometry while preserving the last good monitor.

    Parameters: tmp_path - isolated registry; monkeypatch - detached client environment; desktop - current fake displays.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    import os
    from window_index_files import IndexedWindow, publish_window_index
    seed_session(tmp_path)
    poll(tmp_path)
    expected = sessions.get_session('one', root=tmp_path)['terminal_monitor']
    path = tmp_path / 'outline_window_index.json'
    assert publish_window_index([IndexedWindow('acc-one', 1, 321, 4, 20, 20, 800, 600, 0)], path)
    os.utime(path, (0, 0))
    monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {})
    poll(tmp_path)
    assert sessions.get_session('one', root=tmp_path)['terminal_monitor'] == expected
    print(None)


def test_monitor_poll_reads_attached_clients_once(tmp_path, monkeypatch):
    """Keep monitor sampling prompt even with a large historical session registry.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated client enumeration and desktop.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    for index in range(12):
        seed_session(tmp_path, str(index))
    commands = []
    monkeypatch.setattr(sessions, 'ensure_gui_session_env', lambda: None)
    monkeypatch.setattr(sessions, '_environ_from_pid', lambda pid: {'WINDOWID': '321'})
    monkeypatch.setattr(monitors, 'query_display_state', lambda: display_state())
    monkeypatch.setattr(monitors.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(monitors.subprocess, 'run', lambda argv, **kw:
        commands.append(argv) or subprocess.CompletedProcess(argv, 0,
            'acc-0\t1234\t/dev/pts/test\n' if 'list-clients' in argv else 'X=2000\nY=20\nWIDTH=800\nHEIGHT=600\n', ''))
    poll(tmp_path)
    assert sessions.get_session('0', root=tmp_path)['terminal_monitor']['connector'] == 'DP-4'
    assert len([argv for argv in commands if 'list-clients' in argv]) == 1
    assert all('terminal_monitor' not in sessions.get_session(str(index), root=tmp_path) for index in range(1, 12))
    print(None)


def test_startup_reopen_without_saved_display_avoids_first_monitor(tmp_path, monkeypatch, desktop):
    """Keep sessions with no remembered display off monitor one at startup.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated effects; desktop - mocked display.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path)
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1')
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    monkeypatch.setattr(sessions, 'default_placement_monitor', lambda configured: configured or 1)
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    assert desktop['calls'][0][1]['monitor'] == 2
    print(None)


@pytest.mark.parametrize('geometry,expected', [
    ('X=2000\nY=20\nWIDTH=800\nHEIGHT=600\n', 2),
    ('X=10\nY=20\nWIDTH=800\nHEIGHT=600\n', 1),
])
def test_startup_reopen_returns_to_saved_display(tmp_path, monkeypatch, desktop, geometry, expected):
    """Return each session to its saved display, including monitor one.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated effects; desktop - mocked display;
        geometry - saved terminal rectangle; expected - expected destination monitor.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} geometry={geometry} expected={expected}')
    seed_session(tmp_path)
    desktop['geometry'] = geometry
    poll(tmp_path)
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1')
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    assert desktop['calls'][0][1]['monitor'] == expected
    print(None)


def test_startup_reopen_waits_when_no_other_display(tmp_path, monkeypatch, desktop):
    """Avoid opening the terminal when only the excluded display is connected.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated effects; desktop - mocked display.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop}')
    seed_session(tmp_path)
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1')
    monkeypatch.setattr(monitors, 'query_display_state', lambda: display_state(order=('DP-0',)))
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 1
    assert desktop['calls'] == []
    print(None)


@pytest.mark.parametrize('window_ids', [['321'], []])
def test_startup_attach_reports_windows_after_placement(tmp_path, monkeypatch, desktop, capsys, window_ids):
    """Report the placed XIDs from startup attach without scheduling an early grid.

    Parameters: tmp_path - isolated registry; monkeypatch - desktop mocks; desktop - monitor fixture;
        capsys - captured output; window_ids - mapped windows reported by placement.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} capsys={capsys} window_ids={window_ids}')
    seed_session(tmp_path)
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1')
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    place = Mock(side_effect=lambda pid, **kw: kw['ready_windows'].extend(window_ids))
    monkeypatch.setattr(sessions, 'place_terminal_process', place, raising=False)

    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    place.assert_called_once_with(9876, workspace=5, monitor=2, tile='left', ready_windows=window_ids)
    assert desktop['calls'] == []
    assert f"ACC_STARTUP_READY_WINDOWS={' '.join(window_ids)}\n" in capsys.readouterr().out
    print(None)


@pytest.mark.parametrize("startup,ledger,hidden", [
    (True, '["one"]', True),
    (True, '["different-session"]', False),
    (True, '{"one": true}', False),
    (False, '["one"]', False),
])
def test_hidden_startup_attach_starts_iconified(tmp_path, monkeypatch, desktop, capsys, startup, ledger, hidden):
    """Use the exact saved taskbar identity before mapping a login terminal.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated effects; desktop - display fixture;
        capsys - captured ACC readiness; startup - whether the attach is automatic;
        ledger - saved taskbar JSON; hidden - expected initial visibility.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} capsys={capsys} "
          f"startup={startup} ledger={ledger} hidden={hidden}")
    seed_session(tmp_path)
    (tmp_path / 'model-status-hidden-instances.json').write_text(ledger)
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1' if startup else '0')
    monkeypatch.setattr(sessions, 'ensure_session_live',
                        lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    popen = Mock(return_value=SimpleNamespace(pid=9876))
    monkeypatch.setattr(sessions.subprocess, 'Popen', popen)
    place = Mock(side_effect=lambda pid, **kw: kw['ready_windows'].append('321'))
    monkeypatch.setattr(sessions, 'place_terminal_process', place)

    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    argv = popen.call_args.args[0]
    assert ('--start-as=minimized' in argv) == hidden
    assert ('acc-hidden-startup:one' in argv) == hidden
    if startup:
        expected_options = {'include_minimized': True} if hidden else {}
        place.assert_called_once_with(9876, workspace=5, monitor=2, tile=None if hidden else 'left',
                                      ready_windows=['321'], **expected_options)
        assert 'ACC_STARTUP_READY_WINDOWS=321\n' in capsys.readouterr().out
    else:
        place.assert_not_called()
        assert desktop['calls'][0][1]['tile'] == 'left'
    print(None)


@pytest.mark.parametrize('section', ['windows', 'pending'])
def test_startup_keeps_saved_position_out_of_notes_grid(tmp_path, monkeypatch, desktop, capsys, section):
    """Leave a terminal with an exact saved position out of the login grid.

    Parameters: tmp_path - isolated registry; monkeypatch - isolated effects; desktop - display
        fixture; capsys - captured output; section - where the watcher holds the position.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} desktop={desktop} capsys={capsys} section={section}')
    seed_session(tmp_path)
    tmux_name = sessions.get_session('one', root=tmp_path)['tmux_name']
    record = {'key': f'tmux:{tmux_name}'}
    state = {'windows': {}, 'pending': [], section: {'5': record} if section == 'windows' else [record]}
    (tmp_path / 'afk-window-positions.json').write_text(json.dumps(state))
    monkeypatch.setenv('KBW_STARTUP_RESTORE', '1')
    monkeypatch.setattr(sessions, 'ensure_session_live', lambda *a, **kw: sessions.get_session('one', root=tmp_path))
    monkeypatch.setattr(sessions, 'place_terminal_process', lambda *a, **kw: kw['ready_windows'].append('321'), raising=False)
    assert sessions.attach_session_in_new_terminal('one', root=tmp_path, route_monitor=True) == 0
    assert 'ACC_STARTUP_READY_WINDOWS=\n' in capsys.readouterr().out
    print(None)


def test_title_rescan_checks_liveness_with_one_tmux_call(monkeypatch, tmp_path):
    """Closed bookmarks must not each cost a tmux process while the state lock is held.

    Parameters: monkeypatch - replaces tmux and title effects; tmp_path - isolated registry root.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch} tmp_path={tmp_path}')
    rows = [{'id': str(index), 'kind': 'codex', 'tmux_name': f'acc-codex-{index}'} for index in range(40)]
    commands, read = [], []

    def run(argv, **kwargs):
        """Answer tmux calls with one live session.

        Parameters: argv - command; kwargs - subprocess options.
        Returns: a completed process.
        """
        print(f'argv={argv} kwargs={kwargs}')
        commands.append(list(argv))
        listing = 'list-sessions' in argv
        live = listing or argv[-1] == 'acc-codex-7'
        result = subprocess.CompletedProcess(argv, 0 if live else 1, 'acc-codex-7\nother\n' if listing else '', '')
        print(result)
        return result

    def read_title(name):
        """Record each session treated as live.

        Parameters: name - tmux session name.
        Returns: the current title.
        """
        print(f'name={name}')
        read.append(name)
        print('Same')
        return 'Same'

    monkeypatch.setattr(sessions.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(sessions.subprocess, 'run', run)
    monkeypatch.setattr(sessions, 'remember_session_monitors', lambda *args, **kwargs: None)
    sessions.rescan_live_session_titles(
        root=tmp_path, list_entries=lambda: rows, read_title=read_title,
        write_title=lambda *args: None, compose_title=lambda entry: 'Same')
    assert read == ['acc-codex-7']
    assert [c for c in commands if 'has-session' in c] == []
    assert len([c for c in commands if 'list-sessions' in c]) == 1
    print(None)
