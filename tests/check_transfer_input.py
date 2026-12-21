"""Real-keystroke check for transfer picker editing. Run with system Python on a disposable X display.

Usage: DISPLAY=:N /usr/bin/python3 tests/check_transfer_input.py [SCREENSHOT_DIR]
It replaces that display's clipboard, so do not point it at a desktop in use.
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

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


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    check_text_hotkeys(directory)
    print("transfer input check passed")
