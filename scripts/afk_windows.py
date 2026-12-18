"""One-shot GNOME X11 window placement for the AFK watcher, using system GI."""
import json
import os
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


def displaced(previous, identity, frame, monitors):
    """Check that the same client crossed monitors and its destination still exists.
    Parameters: previous - saved client record; identity - PID and class; frame - current bounds; monitors - screen rectangles.
    Returns: whether to return the client to its old position.
    """
    print(f"previous={previous} identity={identity} frame={frame} monitors={monitors}", file=sys.stderr)
    result = bool(previous and previous[:2] == identity
                  and previous[2] in monitors and monitor_for(frame, monitors) != previous[2])
    print(result, file=sys.stderr)
    return result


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
        frame = list(win.get_geometry())
        if saved is None:
            records[xid] = [*identity, monitor_for(frame, monitors), frame]
        elif displaced(saved.get(xid), identity, frame, monitors):
            mask = Wnck.WindowMoveResizeMask
            win.set_geometry(Wnck.WindowGravity.STATIC, mask.X | mask.Y | mask.WIDTH | mask.HEIGHT,
                             *saved[xid][3])
    display.sync()
    print(records, file=sys.stderr)
    return records


if __name__ == "__main__":
    payload = sys.stdin.read()
    print(json.dumps(window_positions(json.loads(payload) if payload else None)))
