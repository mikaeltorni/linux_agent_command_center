"""Observe session terminals and resolve their saved physical GNOME displays."""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


# Detached window placement may spend five seconds settling the workspace.
PLACEMENT_SETTLE_SECONDS = 10


def query_display_state():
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
            x, y, width, height = rect
            overlaps = [(max(0, min(x + width, row['x'] + row['width']) - max(x, row['x'])) *
                max(0, min(y + height, row['y'] + row['height']) - max(y, row['y'])), row) for row in layout]
            area, row = max(overlaps, key=lambda item: item[0])
            if area > 0:
                result = row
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


def remember_session_monitors(entries: list[dict], root: Path | None = None) -> int:
    """Save changed monitors for attached session clients during the tracker poll.

    Parameters: entries - session registry snapshots; root - optional tracker state root.
    Returns: number of persisted monitor changes.
    """
    print(f'entries={object.__repr__(entries)} root={root}', file=sys.stderr)
    from tracker_sessions import _environ_from_pid, _tmux_clients_for_session, ensure_gui_session_env, locked_registry

    candidates = [entry for entry in entries if entry.get('id') and entry.get('tmux_name')
                  and not placement_is_settling(entry.get('last_opened_at', ''))]
    updates = {}
    if candidates:
        ensure_gui_session_env()
        layout = read_monitor_layout()
        if layout:
            for entry in candidates:
                for pid, _tty in _tmux_clients_for_session(entry['tmux_name']):
                    window_id = _environ_from_pid(pid).get('WINDOWID', '')
                    row = monitor_for_window(window_id, layout)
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
