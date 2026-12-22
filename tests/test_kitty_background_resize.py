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


def _check_fit(grab, difference, w, h, fullscreen):
    """Check centering during preview and proportional fit by the settled frame.

    Parameters: grab - screenshot module; difference - channel arithmetic module;
        w - viewport width; h - viewport height; fullscreen - original size or None.
    Returns: the reference glyph dimensions in the 1600 by 1000 viewport.
    """
    print(f"grab={grab} difference={difference} w={w} h={h} fullscreen={fullscreen}")
    # A busy X server may present the centered preview before the resize callback.
    deadline = time.monotonic() + .15
    while True:
        frame = grab.grab((0, 0, w, h), xdisplay=os.environ["DISPLAY"])
        red, green, _ = frame.split()
        bounds = difference.subtract(red, green).getbbox()
        assert bounds
        left, top, right, bottom = bounds
        assert abs(left + right - w) <= 2 and abs(top + bottom - h) <= 2, (w, h, bounds)
        size = (right - left, bottom - top)
        if fullscreen is None:
            assert 300 <= max(size) <= 502
            fullscreen = size
        if all(abs(actual - original * min(w, h) / 1000) <= 3
               for actual, original in zip(size, fullscreen)):
            break
        assert time.monotonic() < deadline, (w, h, size, fullscreen)
        time.sleep(.01)
    print(fullscreen)
    return fullscreen


@pytest.mark.parametrize("kind", sorted(KNOWN_LOGO_KINDS))
def test_kitty_tracks_center_between_publications(workflow_display, tmp_path, monkeypatch, kind):
    """Check fullscreen, Super+T tile dimensions and live resizes between updates.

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
    monkeypatch.setenv("ACC_KITTY_BACKGROUND_LOGO", "1")
    address = f"unix:@acc-resize-{os.getpid()}"
    control = ["kitty", "@", "--to", address]
    with subprocess.Popen([
        "kitty", "-c", "NONE", "-o", "allow_remote_control=yes", "--listen-on", address,
        "-o", "remember_window_size=no", "-o", "initial_window_width=1600",
        "-o", "initial_window_height=1000", "sleep", "30",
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
            fullscreen = None
            # Check both sides of the stock 100 ms stretched preview interval.
            for w, h, delay in [
                (1600, 1000, .06), (1272, 257, .06), (1272, 258, .23),
                (800, 500, .06), (900, 600, .06), (1000, 700, .06), (1100, 800, .06),
                (650, 930, .23), (780, 480, .06), (651, 931, .23),
            ]:
                subprocess.run(["xdotool", "windowsize", str(xid), str(w), str(h)], check=True)
                time.sleep(delay)
                fullscreen = _check_fit(grab, difference, w, h, fullscreen)
        finally:
            terminal.terminate()
    print(None)
