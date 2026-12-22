"""Real-keystroke check for transfer picker editing. Run with system Python on a disposable X display.

Usage: DISPLAY=:N /usr/bin/python3 tests/check_transfer_input.py [SCREENSHOT_DIR]
It replaces that display's clipboard, so do not point it at a desktop in use.
"""
import os
import queue
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from pathlib import Path

import cairo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from tracker_sessions import pick_focused_transfer_destination

TITLE = "Transfer input check"
ROWS = [("CX1", "ca", 1, [("5h", 95)]), ("CX2", "ca", 2, [("5h", 50)])]
CAPTURE = """import sys, gi
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk
root = Gdk.get_default_root_window()
Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height()).savev(sys.argv[1], "png", [], [])
"""
MODELS = {"ca": [("Astra", "astra", True), ("Sol", "sol", False)]}


def xdo(*args):
    """Send real X input and let GTK process it.
    Parameters: args - xdotool arguments.
    Returns: xdotool output.
    """
    print(f"args={args}", file=sys.stderr)
    output = subprocess.check_output(["xdotool", *args], text=True, timeout=5).strip()
    time.sleep(0.3)
    print(output, file=sys.stderr)
    return output


def set_clipboard(data, target="UTF8_STRING"):
    """Publish clipboard data from another process.
    Parameters: data - payload bytes; target - X selection target.
    Returns: None.
    """
    print(f"bytes={len(data)} target={target}", file=sys.stderr)
    subprocess.run(["xclip", "-selection", "clipboard", "-t", target], input=data,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=5)
    print(None, file=sys.stderr)


def run_picker(steps, screenshot=None, **options):
    """Drive one picker with real input.
    Parameters: steps - xdotool argument tuples or callables; screenshot - optional PNG path;
        options - extra picker arguments.
    Returns: the picker result.
    """
    print(f"steps={steps} screenshot={screenshot} options={options}", file=sys.stderr)
    errors = []

    def drive():
        """Focus the window, play the steps and confirm.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none", file=sys.stderr)
        window = ""
        try:
            window = xdo("search", "--sync", "--onlyvisible", "--name", f"^{TITLE}$").splitlines()[-1]
            xdo("windowfocus", "--sync", window)
            for step in steps:
                step() if callable(step) else xdo(*(window if part == "WINDOW" else part for part in step))
            if screenshot:
                subprocess.run([sys.executable, "-c", CAPTURE, str(screenshot)], check=True, timeout=10)
            xdo("key", "Return")
        except Exception as error:
            errors.append(error)
            subprocess.run(["xdotool", "key", "Escape"], check=False)
        print(None, file=sys.stderr)

    driver = threading.Thread(target=drive, daemon=True)
    driver.start()
    result = pick_focused_transfer_destination(
        TITLE, ROWS, MODELS, lambda harness, model: [("Low", "low", True), ("High", "high", False)], **options)
    driver.join(20)
    if errors:
        raise errors[0]
    print(result, file=sys.stderr)
    return result


def check_text_hotkeys(shots):
    """Check paste, selection, copy and cut, including after a row click.
    Parameters: shots - optional screenshot directory.
    Returns: None.
    """
    print(f"shots={shots}", file=sys.stderr)
    second_row = ("mousemove", "--window", "WINDOW", "60", "166", "click", "1")
    set_clipboard(b"pasted")
    cases = (
        ("paste", [("type", "a "), ("key", "ctrl+v")], "a pasted"),
        ("replace all", [("type", "old"), ("key", "ctrl+a"), ("key", "ctrl+v")], "pasted"),
        ("select word", [("type", "keep old"), ("key", "ctrl+shift+Left"), ("key", "ctrl+v")], "keep pasted"),
        ("select to start", [("type", "old"), ("key", "shift+Home"), ("key", "ctrl+v")], "pasted"),
        ("after row click", [("type", "a "), second_row, ("key", "ctrl+v")], "a pasted"),
        ("select after row click", [("type", "old"), second_row, ("key", "ctrl+a"), ("key", "ctrl+v")], "pasted"),
        ("cut and paste twice", [("type", "ab"), ("key", "ctrl+a"), ("key", "ctrl+x"),
                                 ("key", "ctrl+v"), ("key", "ctrl+v")], "abab"),
    )
    for name, steps, expected in cases:
        result = run_picker(steps, shots and shots / f"{name.replace(' ', '-')}.png")
        assert result and result[2] == expected, (name, result)
        assert result[1] == (2 if second_row in steps else 1), (name, result)
    seen = []
    run_picker([("type", "copied"), ("key", "ctrl+a"), ("key", "ctrl+c"),
                lambda: seen.append(subprocess.check_output(["xclip", "-o", "-selection", "clipboard"], timeout=5))])
    assert seen == [b"copied"], seen
    print(None, file=sys.stderr)


def check_layout():
    """Check that thumbnails share a line and every destination stays visible.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    from gi.repository import GLib, Gtk

    outcome = queue.Queue()

    def measure():
        """Read allocations on the GTK thread.
        Parameters: none.
        Returns: False to remove the idle callback.
        """
        print("parameters=none", file=sys.stderr)
        dialog = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.Dialog) and w.get_visible())
        images, scroll = dialog.get_content_area().get_children()[3:5]
        tops = {child.get_allocation().y for child in images.get_children()[0].get_children()}
        outcome.put((len(tops), scroll.get_allocated_height(), scroll.get_child().get_preferred_height()[1]))
        print(False, file=sys.stderr)
        return False

    GLib.idle_add(measure)
    lines, shown, needed = outcome.get(timeout=5)
    assert lines == 1 and shown >= needed, (lines, shown, needed)
    print(None, file=sys.stderr)


def check_image_paste(shots):
    """Check attaching, removing and rejecting clipboard images.
    Parameters: shots - optional screenshot directory.
    Returns: None.
    """
    print(f"shots={shots}", file=sys.stderr)
    paste = ("key", "ctrl+shift+v")
    with tempfile.TemporaryDirectory() as state:
        os.environ["ACC_TRACKER_STATE_DIR"] = state
        source = Path(state) / "source.png"
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 320, 180)
        context = cairo.Context(surface)
        context.set_source_rgb(1, 0.5, 0)
        context.paint()
        surface.write_to_png(str(source))
        payload = source.read_bytes()
        launcher = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
        capture = runpy.run_path(str(launcher))["capture_clipboard_image"]
        picture = partial(set_clipboard, payload, "image/png")
        broken = partial(set_clipboard, payload[:40], "image/png")

        def slow_capture():
            """Delay a capture so that Enter arrives first.
            Parameters: none.
            Returns: saved image path.
            """
            print("parameters=none", file=sys.stderr)
            time.sleep(1.5)
            path = capture()
            print(path, file=sys.stderr)
            return path

        remove = ("mousemove", "--window", "WINDOW", "60", "145", "click", "1")
        settle = partial(time.sleep, 0.7)
        own_text = [("type", "look"), ("key", "ctrl+a"), ("key", "ctrl+c"), paste, settle]
        cases = (
            ("two images", [("type", "look"), picture, paste, paste, settle, check_layout], capture, 2),
            ("removed image", [("type", "look"), picture, paste, settle, remove, settle], capture, 0),
            ("enter while reading", [("type", "look"), picture, paste], slow_capture, 1),
            ("text is not an image", own_text, capture, 0),
            ("broken image", [("type", "look"), broken, paste, settle], capture, 0),
        )
        for name, steps, reader, expected in cases:
            result = run_picker(steps, shots and shots / f"{name.replace(' ', '-')}.png", capture_image=reader)
            assert result and result[2] == "look" and len(result[5]) == expected, (name, result)
            assert all(Path(path).read_bytes() == payload for path in result[5]), name
    print(None, file=sys.stderr)


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    check_text_hotkeys(directory)
    check_image_paste(directory)
    print("transfer input check passed")
