"""Exercise the ACC help overlay on an available X11 desktop."""
import os
import shutil
import subprocess
import time
import tempfile
from pathlib import Path

import pytest


@pytest.mark.parametrize("close_key", ["Escape", "ctrl+F1"])
def test_overlay_window_opens_and_escape_closes_it(close_key):
    """Open the independent help window and dismiss it using Escape.

    Parameters: close_key - keyboard shortcut used to dismiss the overlay.
    Returns: None.
    """
    print(f"close_key={close_key}")
    if not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not shutil.which("xprop"):
        pytest.skip("X11 display, xdotool and xprop are required")
    root = Path(__file__).resolve().parents[1]
    log = tempfile.TemporaryFile(mode="w+")
    process = subprocess.Popen(["/usr/bin/python3", str(root / "scripts/acc_help_overlay.py")], stdout=subprocess.DEVNULL, stderr=log, text=True)
    try:
        window = ""
        properties = ""
        expected_state = ("_NET_WM_STATE_ABOVE", "_NET_WM_STATE_SKIP_TASKBAR")
        for _ in range(100):
            if process.poll() is not None:
                break
            if not window:
                found = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--pid", str(process.pid), "--name", "ACC command help"],
                    capture_output=True, text=True,
                )
                if found.returncode == 0:
                    window = found.stdout.splitlines()[0]
            if window:
                properties = subprocess.run(
                    ["xprop", "-id", window, "_MOTIF_WM_HINTS", "_NET_WM_STATE"],
                    capture_output=True, text=True, check=True,
                ).stdout
                if all(state in properties for state in expected_state):
                    break
            time.sleep(0.05)
        log.seek(0)
        assert window, f"overlay did not open: {log.read() if process.poll() is not None else 'timed out'}"
        assert "_MOTIF_WM_HINTS" in properties and "0x2, 0x0, 0x0" in properties
        assert all(state in properties for state in expected_state), properties
        subprocess.run(["xdotool", "windowactivate", "--sync", window], check=True)
        subprocess.run(["xdotool", "key", "Page_Down"], check=True)
        subprocess.run(["xdotool", "key", close_key], check=True)
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        log.close()
    print(None)
