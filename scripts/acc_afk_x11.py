"""acc_afk_indicator.py — X11 display layout read/restore, display power and passive pointer checks.
"""
import json
import os
import re
import sys
import tkinter as tk
from acc_native import native_path
import subprocess
from tkinter import Canvas as TkCanvas, TclError
from pathlib import Path
from typing import NamedTuple




MUTTER_DISPLAY_CONFIG = "org.gnome.Mutter.DisplayConfig"
MUTTER_DISPLAY_CALL = [
    "busctl", "--user", "--json=short", "call", MUTTER_DISPLAY_CONFIG,
    "/org/gnome/Mutter/DisplayConfig", MUTTER_DISPLAY_CONFIG,
]
X11_WAKE_CHECK_SECONDS = 20


class X11DisplayLayout(NamedTuple):
    """Mutter's current display identities and restorable layout."""

    serial: int
    connected: set
    active: set
    primary: set
    layout_mode: int
    arguments: list
    positions: dict


def read_x11_display_layout():
    """Read the connected monitors and prepare the current layout for temporary reapplication.

    Parameters: none.
    Returns: the available Mutter layout snapshot, or None if it could not be read.
    """
    print("parameters=none")
    result = None
    try:
        reply = subprocess.check_output(
            [*MUTTER_DISPLAY_CALL, "GetCurrentState"], text=True, stderr=subprocess.DEVNULL, timeout=1,
        )
        serial, monitors, logical, properties = json.loads(reply)["data"]
        connected, active, primary = set(), set(), set()
        current_modes, underscanning, positions = {}, {}, {}
        for spec, modes, options in monitors:
            identity = tuple(spec)
            connected.add(identity)
            for mode_id, width, height, *_, flags in modes:
                if flags.get("is-current", {}).get("data", False):
                    current_modes[identity] = (mode_id, width, height)
            underscanning[identity] = options.get("is-underscanning", {}).get("data")

        arguments = [str(len(logical))]
        complete = True
        for x, y, scale, transform, is_primary, specs, _ in logical:
            arguments.extend([str(x), str(y), str(scale), str(transform), str(is_primary).lower(), str(len(specs))])
            for connector, *details in specs:
                identity = (connector, *details)
                if is_primary:
                    primary.add(identity)
                if identity not in current_modes:
                    complete = False
                    continue
                active.add(identity)
                mode_id, width, height = current_modes[identity]
                positions[identity] = (x, y, width, height, scale, transform)
                arguments.extend([connector, mode_id])
                underscan = underscanning.get(identity)
                if underscan is None:
                    arguments.append("0")
                else:
                    arguments.extend(["1", "enable_underscanning", "b", str(underscan).lower()])

        layout_mode = properties.get("layout-mode", {}).get("data", 1)
        if properties.get("supports-changing-layout-mode", {}).get("data", False):
            arguments.extend(["1", "layout-mode", "u", str(layout_mode)])
        else:
            arguments.append("0")
        result = X11DisplayLayout(serial, connected, active, primary, layout_mode, arguments if complete else [], positions)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as error:
        print(f"AFK display layout unavailable: {error}", flush=True)
    print(result)
    return result




def run_window_helper(mode, payload=""):
    """Run the native X11 helper separately from the dashboard with a bounded wait.

    Parameters: mode - describe or place, or empty for standby snapshots; payload - JSON input.
    Returns: helper output, or an empty string on failure.
    """
    print(f"mode={mode} payload=<redacted>", file=sys.stderr)
    try:
        reply = subprocess.run(
            [str(native_path("acc-afk-windows")), *([mode] if mode else [])],
            input=payload, text=True, capture_output=True, timeout=2, check=True)
        result = reply.stdout
    except (OSError, subprocess.SubprocessError) as error:
        print(f"AFK window recovery unavailable: {error}", file=sys.stderr)
        result = ""
    print(f"result={len(result)} characters", file=sys.stderr)
    return result


def exchange_window_positions(snapshot):
    """Capture window positions before standby or restore them after wake.

    Parameters: snapshot - empty string to capture, otherwise the saved JSON for restoration.
    Returns: helper output, or an empty string on failure.
    """
    print(f"snapshot={snapshot}")
    result = run_window_helper("", snapshot)
    print(result)
    return result




def restore_x11_display_layout(saved, current):
    """Temporarily reapply the pre-standby layout using the latest configuration serial.

    Parameters: saved - layout captured before standby; current - latest layout reported after wake.
    Returns: whether Mutter accepted the temporary configuration.
    """
    print(f"saved={saved} current={current}")
    try:
        subprocess.run(
            [*MUTTER_DISPLAY_CALL, "ApplyMonitorsConfig", "uua(iiduba(ssa{sv}))a{sv}",
             str(current.serial), "1", *saved.arguments],
            capture_output=True, text=True, timeout=2, check=True,
        )
        print("AFK wake restored the pre-standby display layout", flush=True)
        result = True
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or str(error)
        print(f"AFK wake could not restore the display layout: {detail.strip()}", flush=True)
        result = False
    print(result)
    return result


def set_x11_display_power(awake):
    """Request the X server's DPMS off or on state for the displays.

    Parameters: awake - True to wake the displays, False to let them enter standby.
    Returns: whether the X server accepted the request.
    """
    print(f"awake={awake}")
    try:
        subprocess.run(
            ["xset", "dpms", "force", "on" if awake else "off"],
            capture_output=True, timeout=2, check=True,
        )
        result = True
    except (OSError, subprocess.SubprocessError) as error:
        print(f"AFK display power request failed: {error}")
        result = False
    print(f"AFK X11 display power request awake={awake} accepted={result}", flush=True)
    print(result)
    return result


class DesktopPointerMonitor:
    """Read XInput raw pointer button presses without grabbing or focusing."""

    def __init__(self, process):
        """Retain a non-blocking XInput pointer observer process.

        Parameters: self - monitor; process - XInput pointer subprocess.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} process={process}")
        self.process = process
        self.buffer = b""
        self.raw_button = False
        os.set_blocking(process.stdout.fileno(), False)
        print(None)

    def drain(self):
        """Return whether a primary, middle, or secondary mouse button was pressed.

        Parameters: self - monitor.
        Returns: True if a button 1, 2, or 3 RawButtonPress arrived; otherwise False.
        """
        print(f"self={self}")
        try:
            for _ in range(4):
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.buffer += chunk
        except (BlockingIOError, OSError):
            pass
        clicked = False
        lines = self.buffer.split(b"\n")
        self.buffer = lines.pop()
        for line in lines:
            if b"EVENT type" in line:
                self.raw_button = b"RawButtonPress" in line
            elif self.raw_button:
                match = re.match(rb"\s*detail:\s*(\d+)", line)
                if match:
                    self.raw_button = False
                    if int(match.group(1)) in (1, 2, 3):
                        clicked = True
        print(clicked)
        return clicked

    def close(self):
        """Stop the pointer observer process and close its output pipe.

        Parameters: self - monitor.
        Returns: None.
        """
        print(f"self={self}")
        self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        print(None)


def start_desktop_pointer_monitor():
    """Start a passive XInput pointer observer when X11 tools are available.

    Parameters: none.
    Returns: DesktopPointerMonitor instance, or None when unavailable.
    """
    print("parameters=none")
    result = None
    try:
        process = subprocess.Popen(
            ["stdbuf", "-oL", "xinput", "test-xi2", "--root", "Virtual core pointer"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        result = DesktopPointerMonitor(process)
    except (OSError, subprocess.SubprocessError):
        pass
    print(result)
    return result


def pointer_inside_widget(widget, x, y):
    """Check whether root pointer coordinates fall within a mapped Tk widget.

    Parameters: widget - Tk window or Toplevel; x - root pointer x; y - root pointer y.
    Returns: True when widget exists and contains (x, y), otherwise False.
    """
    print(f"widget={widget} x={x} y={y}")
    result = False
    if widget is not None:
        try:
            if not hasattr(widget, "winfo_exists") or widget.winfo_exists():
                left = widget.winfo_rootx()
                top = widget.winfo_rooty()
                width = widget.winfo_width()
                height = widget.winfo_height()
                result = width > 0 and height > 0 and left <= x < left + width and top <= y < top + height
        except TclError:
            result = False
    print(result)
    return result


def pointer_inside_dashboard(window, canvas, x, y):
    """Check whether root pointer coordinates fall inside the dashboard or its day popup.

    Parameters: window - Tk dashboard root; canvas - dashboard canvas; x - root pointer x; y - root pointer y.
    Returns: True if (x, y) is inside the dashboard window or an open day popup.
    """
    print(f"window={window} canvas={canvas} x={x} y={y}")
    popup = getattr(canvas, "_afk_day_popup", None)
    result = pointer_inside_widget(window, x, y) or pointer_inside_widget(popup, x, y)
    print(result)
    return result


def watch_outside_click(window, canvas, dismiss):
    """Watch for mouse clicks outside the dashboard without stealing window focus.

    Parameters: window - Tk dashboard root; canvas - dashboard canvas; dismiss - close callback.
    Returns: a cancel callback to stop watching, or None if unavailable.
    """
    print(f"window={window} canvas={canvas} dismiss={dismiss}")
    if not hasattr(window, "winfo_pointerxy"):
        print(None)
        return None
    monitor = start_desktop_pointer_monitor()
    if monitor is None:
        print(None)
        return None
    active = True
    timer = None

    def handle_pointer(*_args):
        """Dismiss the dashboard if a mouse button press occurred outside its bounds.

        Parameters: _args - optional Tk file handler arguments.
        Returns: None.
        """
        print(f"_args={_args}")
        if active and monitor.drain():
            try:
                x, y = window.winfo_pointerxy()
            except TclError:
                print(None)
                return
            if not pointer_inside_dashboard(window, canvas, x, y):
                dismiss()
        print(None)

    if hasattr(window, "createfilehandler"):
        window.createfilehandler(monitor.process.stdout, tk.READABLE, handle_pointer)
    else:
        def poll():
            """Poll the pointer observer when Tk file handlers are unavailable.

            Parameters: none.
            Returns: None.
            """
            print("parameters=none")
            nonlocal timer
            timer = None
            handle_pointer()
            if active:
                timer = window.after(16, poll)
            print(None)

        timer = window.after(16, poll)

    def cancel():
        """Stop the outside-click observer and clean up its XInput subprocess.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal active, timer
        if active:
            active = False
            if timer is not None:
                try:
                    window.after_cancel(timer)
                except TclError:
                    pass
                timer = None
            if hasattr(window, "deletefilehandler"):
                try:
                    window.deletefilehandler(monitor.process.stdout)
                except TclError:
                    pass
            monitor.close()
        print(None)

    print(cancel)
    return cancel
