"""One-shot GNOME X11 window placement for the AFK watcher, using system GI."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

os.environ.update(GDK_SCALE="1", GDK_BACKEND="x11")

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, Wnck


def monitor_for(frame, monitors):
    """Match a window to the monitor containing most of its frame.
    Parameters: frame - X11 frame rectangle; monitors - current monitor rectangles.
    Returns: the best intersecting rectangle, or None for an offscreen frame.
    """
    print(f"frame={frame} monitors={monitors}", file=sys.stderr)
    x, y, width, height = frame
    best, area = None, 0
    for rect in monitors:
        left, top, w, h = rect
        dx = min(x + width, left + w) - max(x, left)
        dy = min(y + height, top + h) - max(y, top)
        if dx > 0 and dy > 0 and dx * dy > area:
            best, area = rect, dx * dy
    print(best, file=sys.stderr)
    return best


def displaced(previous, identity, placement, monitors):
    """Check that the same client moved, resized or changed state and its display still exists.
    Parameters: previous - saved client record; identity - PID and class; placement - current frame, maximized and fullscreen; monitors - screen rectangles.
    Returns: whether to return the client to its old position.
    """
    print(f"previous={previous} identity={identity} placement={placement} monitors={monitors}", file=sys.stderr)
    result = bool(previous and previous[:2] == identity
                  and previous[2] in monitors and previous[3:] != placement)
    print(result, file=sys.stderr)
    return result


def restore_window(win, placement):
    """Return one client to its saved frame and window state.
    Parameters: win - Wnck window; placement - saved frame, maximized and fullscreen values.
    Returns: None.
    """
    print(f"win={win} placement={placement}", file=sys.stderr)
    frame, maximized, fullscreen = placement
    # Mutter ignores geometry requests while either state is active.
    if win.is_fullscreen():
        win.set_fullscreen(False)
    if win.is_maximized():
        win.unmaximize()
    mask = Wnck.WindowMoveResizeMask
    win.set_geometry(Wnck.WindowGravity.STATIC, mask.X | mask.Y | mask.WIDTH | mask.HEIGHT, *frame)
    if maximized:
        win.maximize()
    if fullscreen:
        win.set_fullscreen(True)
    print(None, file=sys.stderr)


def window_positions(saved):
    """Capture frames or return displaced clients without raising or focusing them.
    Parameters: saved - records keyed by XID, or None for capture.
    Returns: captured records, empty during restoration.
    """
    print(f"saved={saved}", file=sys.stderr)
    screen = Wnck.Screen.get_default()
    screen.force_update()
    display = Gdk.Display.get_default()
    monitors = []
    for index in range(display.get_n_monitors()):
        rect = display.get_monitor(index).get_geometry()
        monitors.append([rect.x, rect.y, rect.width, rect.height])
    records = {}
    for win in screen.get_windows():
        if win.is_skip_tasklist():
            continue
        xid = str(win.get_xid())
        identity = [win.get_pid(), win.get_class_group_name()]
        placement = [list(win.get_geometry()), win.is_maximized(), win.is_fullscreen()]
        if saved is None:
            records[xid] = [*identity, monitor_for(placement[0], monitors), *placement]
        elif displaced(saved.get(xid), identity, placement, monitors):
            restore_window(win, saved[xid][3:])
    display.sync()
    print(records, file=sys.stderr)
    return records


def monitor_rectangles():
    """Read the current monitor rectangles.

    Parameters: none.
    Returns: a list of x, y, width and height lists.
    """
    print("parameters=none", file=sys.stderr)
    display = Gdk.Display.get_default()
    rects = [display.get_monitor(index).get_geometry() for index in range(display.get_n_monitors())]
    result = [[rect.x, rect.y, rect.width, rect.height] for rect in rects]
    print(result, file=sys.stderr)
    return result


def tmux_windows():
    """Find the terminal window of each attached tmux session.

    Parameters: none.
    Returns: session names by XID text.
    """
    print("parameters=none", file=sys.stderr)
    result = {}
    try:
        output = subprocess.run(["tmux", "list-clients", "-F", "#{client_session}\t#{client_pid}"],
                                capture_output=True, text=True, timeout=1).stdout
    except (OSError, subprocess.SubprocessError):
        output = ""
    for line in output.splitlines():
        name, _tab, pid = line.rpartition("\t")
        try:
            environment = Path(f"/proc/{int(pid)}/environ").read_bytes().split(b"\0")
        except (OSError, ValueError):
            continue
        for item in environment:
            if item.startswith(b"WINDOWID="):
                result[item[9:].decode("ascii", "replace")] = name
    print(result, file=sys.stderr)
    return result


def restorable_windows():
    """List ordinary application windows, leaving out dialogs and panels.

    Parameters: none.
    Returns: Wnck windows by XID text.
    """
    print("parameters=none", file=sys.stderr)
    screen = Wnck.Screen.get_default()
    screen.force_update()
    result = {str(win.get_xid()): win for win in screen.get_windows()
              if not win.is_skip_tasklist() and win.get_transient() is None
              and win.get_window_type() == Wnck.WindowType.NORMAL}
    print(list(result), file=sys.stderr)
    return result


def describe_window(win, session, monitors):
    """Describe a window by an identity that survives a reboot.

    Parameters: win - Wnck window; session - attached tmux session or None; monitors - rectangles.
    Returns: identity, hashed title, workspace, monitor and placement.
    """
    print(f"session={session} monitors={monitors}", file=sys.stderr)
    key = f"tmux:{session}" if session else "app:" + "/".join(
        str(part or "") for part in (win.get_class_group_name(), win.get_class_instance_name(), win.get_role()))
    workspace = win.get_workspace()
    frame = list(win.get_geometry())
    result = {"key": key, "title": hashlib.sha256((win.get_name() or "").encode()).hexdigest()[:16],
              "workspace": workspace.get_number() if workspace else None,
              "monitor": monitor_for(frame, monitors),
              "placement": [frame, win.is_maximized(), win.is_fullscreen()]}
    print(result, file=sys.stderr)
    return result


def describe_desktop():
    """Describe monitors and restorable windows.

    Parameters: none.
    Returns: monitor rectangles and window records by XID.
    """
    print("parameters=none", file=sys.stderr)
    monitors, sessions = monitor_rectangles(), tmux_windows()
    result = {"monitors": monitors, "windows": {
        xid: describe_window(win, sessions.get(xid), monitors) for xid, win in restorable_windows().items()}}
    print(result, file=sys.stderr)
    return result


def place_windows(records):
    """Move windows to saved workspaces and positions without focusing them.

    Parameters: records - saved records by XID.
    Returns: XIDs that were moved.
    """
    print(f"records={records}", file=sys.stderr)
    monitors, windows, result = monitor_rectangles(), restorable_windows(), []
    for xid, record in records.items():
        win = windows.get(xid)
        if win is None or record["monitor"] not in monitors:
            continue
        current = win.get_workspace()
        target = None if record["workspace"] is None else Wnck.Screen.get_default().get_workspace(record["workspace"])
        if current and target and current.get_number() != record["workspace"]:
            win.move_to_workspace(target)
        if [list(win.get_geometry()), win.is_maximized(), win.is_fullscreen()] != record["placement"]:
            restore_window(win, record["placement"])
        result.append(xid)
    Gdk.Display.get_default().sync()
    print(result, file=sys.stderr)
    return result


def run_mode(mode, payload):
    """Dispatch one helper request.

    Parameters: mode - describe, place, or anything else for a standby snapshot; payload - JSON text.
    Returns: the JSON-compatible reply.
    """
    print(f"mode={mode} payload={payload}", file=sys.stderr)
    if mode == "describe":
        result = describe_desktop()
    elif mode == "place":
        result = place_windows(json.loads(payload))
    else:
        result = window_positions(json.loads(payload) if payload else None)
    print(result, file=sys.stderr)
    return result


if __name__ == "__main__":
    print(json.dumps(run_mode(sys.argv[1] if len(sys.argv) > 1 else "", sys.stdin.read())))
