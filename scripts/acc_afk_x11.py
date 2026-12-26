"""acc_afk_indicator.py — X11 display layout read/restore, display power and dashboard focus checks.
"""
import json
import sys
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


def same_display_set(saved, current):
    """Limit wake recovery to reconfigurations of the original set of displays.
    Parameters: saved - standby layout; current - latest Mutter layout or None.
    Returns: whether a display change occurred with the same hardware and layout mode.
    """
    print(f"saved={saved} current={current}")
    result = (current is not None and saved.serial != current.serial
              and saved.connected == current.connected and saved.layout_mode == current.layout_mode)
    print(result)
    return result


def complete_desktop(saved, current):
    """Compare the physical displays and coordinate system with the saved desktop.
    Parameters: saved - standby layout; current - latest Mutter layout.
    Returns: whether every saved display is back in its original place.
    """
    print(f"saved={saved} current={current}")
    result = (saved.connected == current.connected and saved.layout_mode == current.layout_mode
              and bool(current.arguments) and saved.primary == current.primary
              and saved.positions == current.positions)
    print(result)
    return result


def matching_desktop(saved, current):
    """Require a display change that ended on the original desktop before moving windows.
    Parameters: saved - standby layout; current - latest Mutter layout or None.
    Returns: whether the original desktop is available again.
    """
    print(f"saved={saved} current={current}")
    result = same_display_set(saved, current) and complete_desktop(saved, current)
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


def layout_needs_restore(saved, current):
    """Detect a reconnected desktop that left a saved display off or mirroring another one.

    Parameters: saved - layout captured before standby; current - latest layout reported after wake.
    Returns: whether the old layout can be reapplied without disabling a newly active display.
    """
    print(f"saved={saved} current={current}")
    # Displays that shared a position before standby were mirrored on purpose.
    mirrored = (len({place[:2] for place in current.positions.values()})
                < len({saved.positions[name][:2] for name in current.positions if name in saved.positions}))
    result = (
        saved.connected == current.connected
        and saved.layout_mode == current.layout_mode
        and current.active <= saved.active
        and (current.active != saved.active or mirrored)
    )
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


def dashboard_has_focus(window):
    """Distinguish a temporary shortcut grab from a genuine X11 focus change.

    Parameters: window - Tk dashboard root receiving FocusOut.
    Returns: True if X11 still focuses a window owned by this Tk application.
    """
    print(f"window={window}")
    result = False
    if hasattr(window, "winfo_pathname"):
        try:
            # Tk reports NotifyNormal even for a keyboard grab. X11 keeps the
            # original focus, usually on Tk's wrapper rather than winfo_id().
            focused = subprocess.check_output(
                ["xdotool", "getwindowfocus", "-f"], stderr=subprocess.DEVNULL, timeout=0.1,
            )
            window.winfo_pathname(int(focused))
            result = True
        except (OSError, ValueError, subprocess.SubprocessError, TclError):
            pass
    print(result)
    return result
