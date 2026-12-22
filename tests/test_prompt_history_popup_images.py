"""Click prompt images in the real history popup on a private X11 display."""

import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

POPUP = """
import sys
sys.path.insert(0, sys.argv[1])
import session_prompt_history as history
history.ensure_gui_session_env = lambda: None
turns = [{"role": "user", "text": "look here \\N{FRAME WITH PICTURE} 1", "images": [sys.argv[2]]},
         {"role": "agent", "text": "I see it"},
         {"role": "user", "text": "broken picture", "images": [sys.argv[3]]}]
sys.exit(history.show_prompt_history_popup("Image history", turns))
"""


@pytest.fixture
def private_display():
    """Start a disposable X server.

    Parameters: none.
    Returns: display name such as ``:99``.
    """
    print("parameters=none")
    if not shutil.which("Xvfb") or not shutil.which("xdotool"):
        pytest.skip("Xvfb and xdotool are needed for the isolated X11 check")
    read_fd, write_fd = os.pipe()
    with subprocess.Popen(["Xvfb", "-displayfd", str(write_fd), "-screen", "0", "1200x900x24", "-nolisten", "tcp"],
                          pass_fds=(write_fd,)) as server:
        os.close(write_fd)
        try:
            with os.fdopen(read_fd) as number:
                assert select.select([number], [], [], 5)[0], "Xvfb did not become ready"
                display = f":{number.readline().strip()}"
            print(display)
            yield display
        finally:
            server.terminate()


def test_popup_shows_images_and_opens_the_clicked_one(tmp_path: Path, private_display: str) -> None:
    """Draw the attachment below its prompt and hand the clicked file to the image viewer.

    Parameters: tmp_path - isolated home, image and viewer record; private_display - X server name.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} private_display={private_display}")
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    image, broken, opened = tmp_path / "a shot.png", tmp_path / "broken.png", tmp_path / "opened"
    pixels = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 1600, 800)
    pixels.fill(0xFF00FFFF)
    pixels.savev(str(image), "png", [], [])
    broken.write_bytes(b"\x89PNG\r\n\x1a\nbroken")
    applications = tmp_path / "data/applications"
    applications.mkdir(parents=True)
    viewer = tmp_path / "viewer"
    viewer.write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{opened}"\n')
    viewer.chmod(0o755)
    (applications / "viewer.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Viewer\nExec={viewer} %f\nMimeType=image/png;\n")
    (applications / "mimeapps.list").write_text("[Default Applications]\nimage/png=viewer.desktop\n")
    env = {**os.environ, "DISPLAY": private_display, "GDK_BACKEND": "x11", "NO_AT_BRIDGE": "1",
           "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data"), "XDG_CONFIG_HOME": str(tmp_path / "config"),
           "ACC_TRACKER_STATE_DIR": str(tmp_path / "state")}
    env.pop("XAUTHORITY", None)
    env.pop("WAYLAND_DISPLAY", None)
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    screenshot = tmp_path / "screen.png"
    capture = ("import gi,sys; gi.require_version('Gdk','3.0'); from gi.repository import Gdk; "
               "w=Gdk.get_default_root_window(); "
               "Gdk.pixbuf_get_from_window(w,0,0,1200,900).savev(sys.argv[1],'png',[],[])")
    with subprocess.Popen([sys.executable, "-c", POPUP, str(scripts), str(image), str(broken)], env=env) as popup:
        try:
            points = []
            deadline = time.monotonic() + 15
            while not points and time.monotonic() < deadline:
                assert popup.poll() is None, "popup exited early"
                time.sleep(0.3)
                subprocess.run([sys.executable, "-c", capture, str(screenshot)], env=env, check=True)
                shot = GdkPixbuf.Pixbuf.new_from_file(str(screenshot))
                data, stride, channels = shot.get_pixels(), shot.get_rowstride(), shot.get_n_channels()
                points = [(x, y) for y in range(0, 900, 4) for x in range(0, 1200, 4)
                          if data[y * stride + x * channels:][:3] == b"\xff\x00\xff"]
            assert points, "image was not drawn"
            width = points[-1][0] - points[0][0]
            height = points[-1][1] - points[0][1]
            assert width > 200 and abs(width / height - 2) < 0.1, "image is tiny or distorted"
            x, y = points[len(points) // 2]
            subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], env=env, check=True)
            while not (opened.exists() and opened.read_text()) and time.monotonic() < deadline + 5:
                time.sleep(0.1)
            assert opened.read_text() == str(image)
            assert popup.poll() is None, "opening an image closed the history"
        finally:
            popup.terminate()
    print(None)
