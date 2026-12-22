"""Exercise automatic dashboard dismissal on an isolated X11 desktop."""

import hashlib
import os
import shutil
import socket
import subprocess
import time
import sys
from pathlib import Path

import pytest

from test_afk_indicator_common import _load_afk_module, _status_launcher, isolate_display_session


@pytest.mark.parametrize("event", ["motion", "key", "captured"])
def test_first_input_before_refresh(monkeypatch, tmp_path, event):
    """Dismiss on one input between ticks, keeping media and manual toggles independent.

    Parameters: monkeypatch - desktop patches, tmp_path - isolated runtime, event - wake input.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} event={event}")
    if not all(shutil.which(tool) for tool in ("Xvfb", "xdotool", "xinput", "xmodmap")):
        pytest.skip("requires an isolated X11 desktop and input tools")
    for name in ("HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "ACC_TRACKER_STATE_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", "10")
    (tmp_path / "agent_status_snapshot.json").write_text('{"entries":[{"phase":"RUNNING"}]}')
    with subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp"], stdout=subprocess.PIPE) as server:
        try:
            display = server.stdout.readline().decode().strip()
            assert display.isdigit()
            monkeypatch.setenv("DISPLAY", ":" + display)
            # Keep Tcl's cached X connection inside the lifetime of this server.
            subprocess.run([sys.executable, __file__, event], check=True, timeout=8)
        finally:
            server.terminate()
    print(None)


def exercise_input(root, event, runtime):
    """Send one wake event on the private display and verify the hotkey still toggles.

    Parameters: root - dashboard window, event - input kind, runtime - socket namespace.
    Returns: None.
    """
    print(f"root={root} event={event} runtime={runtime}")
    root.update()
    assert root.winfo_viewable()
    subprocess.run(["xdotool", "key", "XF86AudioPlay"], check=True)
    root.after(60, root.quit)
    root.tk.mainloop()
    assert root.winfo_viewable()
    start = time.monotonic()
    if event == "captured":
        address = "\0acc-afk-" + hashlib.sha256(os.fsencode(runtime)).hexdigest()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.sendto(b"activity", address)
    else:
        action = ["mousemove", "1", "1"] if event == "motion" else ["keydown", "a"]
        subprocess.run(["xdotool", *action], check=True)
    while root.winfo_viewable() and time.monotonic() - start < 0.2:
        root.update()
        time.sleep(0.002)
    print(f"{event} elapsed={time.monotonic() - start}")
    assert not root.winfo_viewable()
    launcher = _status_launcher()
    subprocess.run(["bash", "-c", launcher], check=True)
    root.update()
    subprocess.run(["xdotool", "mousemove", "50", "50", "key", "b"], check=True)
    root.after(60, root.quit)
    root.tk.mainloop()
    assert root.winfo_viewable()
    subprocess.run(["bash", "-c", launcher], check=True)
    root.update()
    assert not root.winfo_viewable()
    print(None)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    module = _load_afk_module("afk_first_input")
    module.idle_milliseconds = lambda: 60000
    module.spotify_playback_title = lambda **kw: None
    module.draw_dashboard = lambda *args: None
    root = module.tk.Tk()
    module.tk.Tk = lambda: root
    root.mainloop = lambda: exercise_input(root, sys.argv[1], Path(os.environ["XDG_RUNTIME_DIR"]))
    try:
        module.watch()
    finally:
        root.destroy()
