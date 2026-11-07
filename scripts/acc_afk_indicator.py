#!/usr/bin/env python3
"""Read the ACC agent snapshot for the AFK indicator."""
import argparse
import json
import os
import re
import subprocess
import tkinter as tk
from pathlib import Path


def read_snapshot(path):
    """Read a published snapshot, tolerating missing or malformed data.

    Parameters: path - snapshot file path.
    Returns: snapshot dictionary or an empty dictionary.
    """
    print(f"path={path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        result = value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        result = {}
    print(result)
    return result


def format_status(snapshot):
    """Format the published agent identities and phases.

    Parameters: snapshot - decoded publisher document.
    Returns: human-readable status lines.
    """
    print(f"snapshot={snapshot}")
    rows = snapshot.get("entries", [])
    if not isinstance(rows, list):
        rows = []
    lines = [" · ".join(filter(None, [f"{row.get('tmux_name') or row.get('key') or 'Agent'}: {row.get('phase') or 'UNKNOWN'}", str(row.get("kind") or ""), str(row.get("project_path") or ""), str(row.get("last_activity_ago") or "")])) for row in rows if isinstance(row, dict)]
    result = "\n".join(lines) if lines else "No agents"
    print(result)
    return result


def read_afk_timeout(path):
    """Read only the configured delay from tracker preferences.

    Parameters: path - tracker settings file.
    Returns: a positive timeout in seconds, defaulting to 300.
    """
    print(f"path={path}")
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        value = settings.get("afk_timeout_seconds", 300) if isinstance(settings, dict) else 300
    except (OSError, ValueError):
        value = 300
    result = value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 300
    print(result)
    return result


def idle_milliseconds():
    """Read GNOME's desktop-wide idle counter.

    Parameters: none.
    Returns: idle milliseconds, or None when the monitor is unavailable.
    """
    print("parameters=none")
    try:
        output = subprocess.check_output(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path", "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        match = re.fullmatch(r"\(uint64 (\d+),\)\s*", output)
        result = int(match.group(1)) if match else None
    except (OSError, subprocess.SubprocessError):
        result = None
    print(result)
    return result


def primary_geometry():
    """Read the X11 primary monitor geometry when available.

    Parameters: none.
    Returns: Tk geometry string, or None when unavailable.
    """
    print("parameters=none")
    try:
        output = subprocess.check_output(["xrandr", "--query"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        match = re.search(r"^\S+ connected primary (\d+x\d+[+-]\d+[+-]\d+)", output, re.MULTILINE)
        result = match.group(1) if match else None
    except (OSError, subprocess.SubprocessError):
        result = None
    print(result)
    return result


def inset_geometry(geometry):
    """Center a window at ninety percent of the monitor dimensions.

    Parameters: geometry - X11 monitor geometry.
    Returns: centered Tk geometry, or None for an invalid geometry.
    """
    print(f"geometry={geometry}")
    match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry or "")
    result = None
    if match:
        width, height, x, y = map(int, match.groups())
        inner_width, inner_height = round(width * 0.9), round(height * 0.9)
        result = f"{inner_width}x{inner_height}{x + (width - inner_width) // 2:+d}{y + (height - inner_height) // 2:+d}"
    print(result)
    return result


def watch():
    """Show status after five minutes idle and hide it on activity.

    Parameters: none.
    Returns: None when the window closes.
    """
    print("parameters=none")
    window = tk.Tk()
    geometry = inset_geometry(primary_geometry())
    if geometry:
        window.geometry(geometry)
    window.attributes("-alpha", 0.8)
    window.attributes("-topmost", True)
    window.withdraw()
    label = tk.Label(window, text="Agent status", font=("Sans", 32), bg="#111827", fg="#f9fafb", justify="left")
    label.pack(fill="both", expand=True)
    visible = False

    def tick():
        """Refresh idle state and the published status.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal visible
        idle = idle_milliseconds()
        state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
        timeout = read_afk_timeout(state / "settings.json")
        should_show = idle is not None and idle >= timeout * 1000
        if should_show:
            label.config(text=format_status(read_snapshot(state / "agent_status_snapshot.json")))
        if should_show and not visible:
            window.deiconify()
        elif visible and not should_show:
            window.withdraw()
        visible = should_show
        window.after(1000, tick)
        print(None)

    tick()
    window.mainloop()
    print(None)


def main():
    """Print the current indicator status.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    parser = argparse.ArgumentParser(description="Show ACC agent status")
    parser.add_argument("--watch", action="store_true", help="show a window while idle")
    args = parser.parse_args()
    if args.watch:
        watch()
        print(None)
        return
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    snapshot = read_snapshot(state / "agent_status_snapshot.json")
    result = format_status(snapshot)
    print(result)
    print(None)


if __name__ == "__main__":
    main()
