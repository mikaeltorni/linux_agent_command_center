"""Exercise real Kitty resizing between two ACC status publications."""

import json
import os
import shutil
import subprocess
import time

import pytest

from kitty_background_logo import BackgroundLogoStyle, KittyBackgroundLogoSync, KNOWN_LOGO_KINDS
from kitty_outline import KittyOutlineTarget
from test_workflow_overlay_x11 import workflow_display


@pytest.mark.parametrize("kind", sorted(KNOWN_LOGO_KINDS))
def test_kitty_tracks_center_between_publications(workflow_display, tmp_path, monkeypatch, kind):
    """Resize the same terminal repeatedly with no intervening tracker updates.

    Parameters: workflow_display - private X11 server; tmp_path - isolated cache; monkeypatch - child environment; kind - harness artwork.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind}")
    grab = pytest.importorskip("PIL.ImageGrab")
    difference = pytest.importorskip("PIL.ImageChops")
    if not shutil.which("kitty"):
        pytest.skip("Kitty is needed for the live resize check")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_KITTY_BACKGROUND_LOGO", "1")
    address = f"unix:@acc-resize-{os.getpid()}"
    control = ["kitty", "@", "--to", address]
    with subprocess.Popen([
        "kitty", "-c", "NONE", "-o", "allow_remote_control=yes", "--listen-on", address,
        "-o", "remember_window_size=no", "-o", "initial_window_width=800",
        "-o", "initial_window_height=500", "sleep", "30",
    ], stderr=subprocess.PIPE) as terminal:
        try:
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                query = subprocess.run([*control, "ls"], capture_output=True, timeout=3)
                if query.returncode == 0 and json.loads(query.stdout):
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Kitty did not publish its window")
            # Detached ACC terminals outlive the launcher reading their stderr.
            terminal.stderr.close()
            window = json.loads(query.stdout)[0]
            xid = window["platform_window_id"]
            target = KittyOutlineTarget("note", address, str(window["tabs"][0]["windows"][0]["id"]), xid)
            sync = KittyBackgroundLogoSync(cache_dir=tmp_path, opacity=0.6)
            styles = {"note": BackgroundLogoStyle(kind, "bugfix")}
            # Replace an existing image set by the previous ACC release.
            old = KittyBackgroundLogoSync(cache_dir=tmp_path, layout="scaled")
            assert old.sync(styles=styles, targets=[target])
            assert sync.sync(styles=styles, targets=[target])
            time.sleep(0.2)
            errors = []
            # Sample both the live preview and the redraw after Kitty's 100ms debounce.
            for w, h, delay in [
                (800, 500, .06), (900, 600, .06), (1000, 700, .06), (1100, 800, .06),
                (650, 930, .23), (780, 480, .06), (651, 931, .23),
            ]:
                subprocess.run(["xdotool", "windowsize", str(xid), str(w), str(h)], check=True)
                time.sleep(delay)
                frame = grab.grab((0, 0, w, h), xdisplay=os.environ["DISPLAY"])
                red, green, _ = frame.split()
                bounds = difference.subtract(red, green).getbbox()
                print(f"frame={w}x{h} bounds={bounds}")
                assert bounds
                left, top, right, bottom = bounds
                errors.append((abs(left + right - w), abs(top + bottom - h)))
            assert all(x <= 2 and y <= 2 for x, y in errors), errors
        finally:
            terminal.terminate()
    print(None)
