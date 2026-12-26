"""Observe session terminals and resolve their saved physical GNOME displays."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


# Detached window placement may spend five seconds settling the workspace.
PLACEMENT_SETTLE_SECONDS = 10
# Matches the AFK watcher's recovery limit, so an abandoned file cannot block polling.
WINDOW_RECOVERY_SECONDS = 600


def query_native_display_state():
    """Read GNOME’s active display configuration without changing the desktop.

    Parameters: none.
    Returns: an unpacked Mutter response with current modes, or None when unavailable.
    """
    print('parameters=none', file=sys.stderr)
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        print(None, file=sys.stderr)
        return None
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(
            'org.gnome.Mutter.DisplayConfig', '/org/gnome/Mutter/DisplayConfig',
            'org.gnome.Mutter.DisplayConfig', 'GetCurrentState', None, None,
            Gio.DBusCallFlags.NONE, 1500, None,
        ).unpack()
    except GLib.Error:
        result = None
    if result is not None:
        serial, physical, logical, properties = result
        result = (serial, [(spec, [mode for mode in modes if mode[6].get('is-current')], {})
                          for spec, modes, _props in physical],
                  logical, {'layout-mode': properties.get('layout-mode')})
    print(result, file=sys.stderr)
    return result


def parse_display_state(payload: str):
    """Decode the system Python probe's structured display response.

    Parameters: payload - JSON response from the private display probe.
    Returns: a display-state tuple/list, or None when malformed or unavailable.
    """
    print(f'payload={payload}', file=sys.stderr)
    try:
        result = json.loads(payload)
        if not isinstance(result, list) or len(result) != 4 or not isinstance(result[3], dict):
            result = None
    except (TypeError, ValueError):
        result = None
    print(result, file=sys.stderr)
    return result


def query_display_state():
    """Read GNOME displays with system Python if the current environment lacks access.

    Parameters: none.
    Returns: the active display response, or None when querying is unavailable.
    """
    print('parameters=none', file=sys.stderr)
    result = query_native_display_state()
    system_python = Path('/usr/bin/python3')
    if result is None and system_python.exists() and (
        sys.prefix != sys.base_prefix or Path(sys.executable).resolve() != system_python.resolve()
    ):
        try:
            response = subprocess.run([str(system_python), str(Path(__file__).resolve()), '--display-state'],
                check=False, capture_output=True, text=True, timeout=3)
            result = parse_display_state(response.stdout) if response.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            result = None
    print(result, file=sys.stderr)
    return result


def parse_monitor_layout(state) -> list[dict]:
    """Convert Mutter’s active logical displays to numbered rectangles and identities.

    Parameters: state - unpacked GetCurrentState response or None.
    Returns: active displays with 1-based GNOME numbers and physical identity specs.
    """
    print(f'state={state}', file=sys.stderr)
    result = []
    if state is not None:
        _serial, physical, logical, properties = state
        modes = {tuple(panel[0]): panel[1] for panel in physical}
        for index, (x, y, scale, transform, _primary, specs, _props) in enumerate(logical):
            if not specs or index >= 6:
                continue
            mode = next((mode for mode in modes.get(tuple(specs[0]), [])
                         if mode[6].get('is-current')), None)
            if mode is None:
                continue
            divisor = scale if properties.get('layout-mode') == 1 else 1
            if divisor <= 0:
                continue
            width, height = round(mode[1] / divisor), round(mode[2] / divisor)
            if transform in (1, 3, 5, 7):
                width, height = height, width
            if width <= 0 or height <= 0:
                continue
            connector, vendor, product, serial = specs[0]
            result.append({'monitor': index + 1, 'connector': connector,
                'vendor': vendor, 'product': product, 'serial': serial,
                'x': x, 'y': y, 'width': width, 'height': height})
    print(result, file=sys.stderr)
    return result


def read_monitor_layout() -> list[dict]:
    """Discover active displays using GNOME’s monitor numbering.

    Parameters: none.
    Returns: display geometry and identity rows, empty when unavailable.
    """
    print('parameters=none', file=sys.stderr)
    result = parse_monitor_layout(query_display_state())
    print(result, file=sys.stderr)
    return result


def parse_window_geometry(payload: str) -> tuple[int, int, int, int] | None:
    """Convert an xdotool shell geometry response to a rectangle.

    Parameters: payload - getwindowgeometry --shell output.
    Returns: x, y, width and height, or None for invalid geometry.
    """
    print(f'payload={payload}', file=sys.stderr)
    fields = dict(line.split('=', 1) for line in payload.splitlines() if '=' in line)
    try:
        result = tuple(int(fields[key]) for key in ('X', 'Y', 'WIDTH', 'HEIGHT'))
        if result[2] <= 0 or result[3] <= 0:
            result = None
    except (KeyError, ValueError):
        result = None
    print(result, file=sys.stderr)
    return result


def monitor_for_rectangle(rect: tuple[int, int, int, int], layout: list[dict]) -> dict | None:
    """Resolve the display containing the greatest area of a terminal rectangle.

    Parameters: rect - x, y, width, height in desktop coordinates; layout - GNOME logical displays.
    Returns: the overlapping physical display, or None when off-screen or invalid.
    """
    print(f'rect={rect} layout={layout}', file=sys.stderr)
    result = None
    x, y, width, height = rect
    if width > 0 and height > 0 and layout:
        overlaps = [(max(0, min(x + width, row['x'] + row['width']) - max(x, row['x'])) *
            max(0, min(y + height, row['y'] + row['height']) - max(y, row['y'])), row) for row in layout]
        area, row = max(overlaps, key=lambda item: item[0])
        if area > 0:
            result = row
    print(result, file=sys.stderr)
    return result


def monitor_for_window(window_id: str, layout: list[dict]) -> dict | None:
    """Find the display holding the greatest part of one attached terminal.

    Parameters: window_id - explicit client XID; layout - current GNOME display rows.
    Returns: the overlapping display, or None when observation fails.
    """
    print(f'window_id={window_id} layout={layout}', file=sys.stderr)
    xdotool = shutil.which('xdotool')
    result = None
    if xdotool and str(window_id).isdigit() and int(window_id) > 0 and layout:
        try:
            response = subprocess.run([xdotool, 'getwindowgeometry', '--shell', str(window_id)],
                check=False, capture_output=True, text=True, timeout=1)
            rect = parse_window_geometry(response.stdout) if response.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            rect = None
        if rect:
            result = monitor_for_rectangle(rect, layout)
    print(result, file=sys.stderr)
    return result


def saved_monitor_target(saved: object) -> int | None:
    """Resolve a remembered display against the currently connected monitors.

    Parameters: saved - session terminal_monitor identity or invalid legacy data.
    Returns: its current GNOME monitor number, or None when missing or unavailable.
    """
    print(f'saved={saved}', file=sys.stderr)
    result = None
    if isinstance(saved, dict) and all(isinstance(saved.get(key), str) and saved[key]
                                     for key in ('connector', 'vendor', 'product')):
        layout = read_monitor_layout()
        exact = [row for row in layout if all(row[key] == saved.get(key)
                  for key in ('connector', 'vendor', 'product', 'serial'))]
        # A uniquely identified panel can survive moving to a different port.
        matches = exact or [row for row in layout if saved.get('serial') and
            all(row[key] == saved.get(key) for key in ('vendor', 'product', 'serial'))]
        if len(matches) == 1:
            result = matches[0]['monitor']
    print(result, file=sys.stderr)
    return result


def placement_is_settling(opened_at: str) -> bool:
    """Protect a saved preference while a reopened terminal is still being placed.

    Parameters: opened_at - registry last-open timestamp.
    Returns: True during the initial detached placement settling period.
    """
    print(f'opened_at={opened_at}', file=sys.stderr)
    try:
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(opened_at)).total_seconds()
        result = elapsed < PLACEMENT_SETTLE_SECONDS
    except (TypeError, ValueError):
        result = False
    print(result, file=sys.stderr)
    return result


def current_indexed_windows(root: Path | None = None) -> dict:
    """Read published terminal geometry only when it was written during this boot.

    Parameters: root - optional tracker state directory.
    Returns: current published windows by stable note or tmux identity; older-boot snapshots are ignored.
    """
    print(f'root={root}', file=sys.stderr)
    from tracker_sessions import state_dir

    path = (root or state_dir()) / 'outline_window_index.json'
    result = {}
    try:
        if path.stat().st_mtime >= time.time() - time.monotonic():
            rows = json.loads(path.read_text(encoding='utf-8'))['windows']
            result = {row['note_id']: SimpleNamespace(**row) for row in rows}
    except (OSError, ValueError, KeyError, TypeError):
        result = {}
    print(result, file=sys.stderr)
    return result


def window_recovery_pending(root: Path | None = None) -> bool:
    """Check whether the AFK watcher still has to return windows after monitor standby.

    Parameters: root - optional tracker state root.
    Returns: whether a recently updated recovery file exists.
    """
    print(f'root={root}', file=sys.stderr)
    from tracker_sessions import state_dir

    try:
        written = ((root or state_dir()) / 'afk-window-recovery.json').stat().st_mtime
        result = time.time() - written < WINDOW_RECOVERY_SECONDS
    except OSError:
        result = False
    print(result, file=sys.stderr)
    return result


def has_saved_position(tmux_name: str, root: Path | None = None) -> bool:
    """Check whether the AFK watcher will return a session's terminal to an exact position.

    Parameters: tmux_name - recorded tmux session; root - optional tracker state root.
    Returns: whether a position is saved for the session.
    """
    print(f'tmux_name={tmux_name} root={root}', file=sys.stderr)
    from tracker_sessions import state_dir
    try:
        data = json.loads(((root or state_dir()) / 'afk-window-positions.json').read_text())
        records = [*data['windows'].values(), *data.get('closed', []), *data['pending']]
        result = any(record['key'] == f'tmux:{tmux_name}' for record in records)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        result = False
    print(result, file=sys.stderr)
    return result


def returning_position(tmux_name: str, root: Path | None = None) -> dict | None:
    """Find the position the AFK watcher still has to return a session's window to.

    Parameters: tmux_name - recorded tmux session; root - optional tracker state root.
    Returns: the waiting record with its zero-based workspace, or None when nothing waits.
    """
    print(f'tmux_name={tmux_name} root={root}', file=sys.stderr)
    from tracker_sessions import state_dir
    try:
        data = json.loads(((root or state_dir()) / 'afk-window-positions.json').read_text())
        records = list(data['pending'])
        # Open and closed windows wait for a return only after a reboot.
        if data['boot'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip():
            records += [*data['windows'].values(), *data['closed']]
        result = next((record for record in records if record['key'] == f'tmux:{tmux_name}'), None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        result = None
    print(result, file=sys.stderr)
    return result


def saved_display_absent(saved: object, layout: list[dict]) -> bool:
    """Check whether a valid remembered display is missing from the current desktop.

    Parameters: saved - session terminal_monitor value; layout - connected monitor rows.
    Returns: whether the preference should wait for its display to return.
    """
    print(f'saved={saved} layout={layout}', file=sys.stderr)
    keys = ('vendor', 'product', 'serial')
    result = (isinstance(saved, dict) and all(isinstance(saved.get(key), str) for key in ('connector', *keys))
              and not any(all(row[key] == saved[key] for key in keys) for row in layout))
    print(result, file=sys.stderr)
    return result


def remember_session_monitors(entries: list[dict], root: Path | None = None) -> int:
    """Save actual monitors using client geometry or the current published outline positions.

    Parameters: entries - session registry snapshots; root - optional tracker state root.
    Returns: number of persisted monitor changes.
    """
    print(f'entries={object.__repr__(entries)} root={root}', file=sys.stderr)
    from tracker_sessions import _environ_from_pid, _tmux_client_sessions, ensure_gui_session_env, locked_registry

    clients = _tmux_client_sessions()
    candidates = [entry for entry in entries if entry.get('id') and clients.get(entry.get('tmux_name'))
                  and not placement_is_settling(entry.get('last_opened_at', ''))]
    updates = {}
    if candidates and not window_recovery_pending(root):
        ensure_gui_session_env()
        layout = read_monitor_layout()
        published = current_indexed_windows(root)
        if layout:
            for entry in candidates:
                if saved_display_absent(entry.get('terminal_monitor'), layout):
                    continue
                for pid, _tty in clients[entry['tmux_name']]:
                    window_id = _environ_from_pid(pid).get('WINDOWID', '')
                    row = monitor_for_window(window_id, layout)
                    if row is None:
                        note_id = (entry.get('launch_env') or {}).get('KBW_IN_PROGRESS_NOTE_ID', '')
                        window = published.get(entry['tmux_name']) or published.get(note_id)
                        if window is not None and (not window_id or str(window.x11_id) == window_id):
                            row = monitor_for_rectangle((window.x, window.y, window.width, window.height), layout)
                    if row is None:
                        continue
                    saved = {key: row[key] for key in ('connector', 'vendor', 'product', 'serial')}
                    if saved != entry.get('terminal_monitor'):
                        updates[entry['id']] = saved
                    break
    count = 0
    if updates:
        with locked_registry(root) as data:
            for session_id, saved in updates.items():
                entry = data['sessions'].get(session_id)
                if isinstance(entry, dict) and entry.get('terminal_monitor') != saved:
                    entry['terminal_monitor'] = saved
                    count += 1
    print(count, file=sys.stderr)
    return count


def parse_probe_args(argv: list[str] | None):
    """Validate the internal system-Python display-probe invocation.

    Parameters: argv - private command arguments, or None for process argv.
    Returns: parsed flags for the zero-operand display query.
    """
    print(f'argv={argv}', file=sys.stderr)
    parser = argparse.ArgumentParser(description='Internal ACC display probe.')
    parser.add_argument('--display-state', action='store_true', required=True)
    result = parser.parse_args(argv)
    print(result, file=sys.stderr)
    return result


def emit_native_display_state() -> int:
    """Emit structured displays without loading a provider's Python environment.

    Parameters: none.
    Returns: zero on success, one when system GNOME bindings or display state are unavailable.
    """
    print('parameters=none', file=sys.stderr)
    state = query_native_display_state()
    print(json.dumps(state))
    result = 0 if state is not None else 1
    print(result, file=sys.stderr)
    return result


def main(argv: list[str] | None = None) -> int:
    """Dispatch the private native display query after validating its shape.

    Parameters: argv - private command arguments or None for process argv.
    Returns: the native display query's exit status.
    """
    print(f'argv={argv}', file=sys.stderr)
    parse_probe_args(argv)
    result = emit_native_display_state()
    print(result, file=sys.stderr)
    return result


if __name__ == '__main__':
    raise SystemExit(main())
