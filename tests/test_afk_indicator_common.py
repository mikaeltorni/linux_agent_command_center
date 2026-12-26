"""Shared helpers, fixtures, and constants for the test_afk_indicator test modules.

Split out of tests/test_afk_indicator.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "acc_afk_indicator.py"


@pytest.fixture(autouse=True)
def isolate_display_session(monkeypatch):
    """Keep simulated watch loops detached from the actual desktop power controls.

    Parameters: monkeypatch - isolated environment patches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    # Simulated input sequences use a ten-second clock. The default-delay test clears this override.
    monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", "10")
    print(None)


class _ManualWindow:
    """Fake Tk root recording visibility, focus, bindings and destruction."""

    def __init__(self):
        """Create the recording window.

        Parameters: self - window instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.handlers = {}
        self.events = []
        self.calls = 0
        self.destroyed = False
        self.focused = False
        print(None)

    def overrideredirect(self, value):
        """Record the override-redirect flag.

        Parameters: self - window; value - flag.
        Returns: None.
        """
        print(f"self={self} value={value}")
        self.events.append(("overrideredirect", value))
        print(None)

    def geometry(self, value):
        """Record the window geometry.

        Parameters: self - window; value - geometry string.
        Returns: None.
        """
        print(f"self={self} value={value}")
        self.events.append(("geometry", value))
        print(None)

    def attributes(self, name, value):
        """Record a window attribute change.

        Parameters: self - window; name - attribute; value - value.
        Returns: None.
        """
        print(f"self={self} name={name} value={value}")
        self.events.append((name, value))
        print(None)

    def lift(self):
        """Record a raise request.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        print(None)

    def withdraw(self):
        """Record hiding the window.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        self.events.append("hide")
        print(None)

    def deiconify(self):
        """Record showing the window.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        self.events.append("show")
        print(None)

    def focus_force(self):
        """Record the forced input focus used for click-away detection.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        self.focused = True
        self.events.append("focus_force")
        print(None)

    def destroy(self):
        """Record window destruction.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        self.destroyed = True
        self.events.append("destroy")
        print(None)

    def bind(self, sequence, handler):
        """Store an event binding.

        Parameters: self - window; sequence - event pattern; handler - callback.
        Returns: None.
        """
        print(f"self={self} sequence={sequence} handler={handler}")
        self.handlers[sequence] = handler
        print(None)

    def after(self, delay, callback):
        """Run a bounded number of simulated ticks.

        Parameters: self - window; delay - milliseconds; callback - tick.
        Returns: None.
        """
        print(f"self={self} delay={delay} callback={callback}")
        self.calls += 1
        if self.calls < 3 and not self.destroyed:
            callback()
        print(None)

    def update_idletasks(self):
        """No-op layout pass.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        print(None)

    def mainloop(self):
        """Finish the simulated event loop.

        Parameters: self - window.
        Returns: None.
        """
        print(f"self={self}")
        print(None)


class _ManualCanvas:
    """Fake Tk canvas recording bindings and card regions."""

    def __init__(self):
        """Create the recording canvas.

        Parameters: self - canvas instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.handlers = {}
        print(None)

    def pack(self, **kwargs):
        """No-op geometry manager call.

        Parameters: self - canvas; kwargs - pack options.
        Returns: None.
        """
        print(f"self={self} kwargs={kwargs}")
        print(None)

    def bind(self, sequence, handler):
        """Store an event binding.

        Parameters: self - canvas; sequence - event pattern; handler - callback.
        Returns: None.
        """
        print(f"self={self} sequence={sequence} handler={handler}")
        self.handlers[sequence] = handler
        print(None)

    def delete(self, *args):
        """No-op clear.

        Parameters: self - canvas; args - item specifiers.
        Returns: None.
        """
        print(f"self={self} args={args}")
        print(None)

    def configure(self, **kwargs):
        """No-op configure.

        Parameters: self - canvas; kwargs - options.
        Returns: None.
        """
        print(f"self={self} kwargs={kwargs}")
        print(None)

    def winfo_width(self):
        """Report the fake width.

        Parameters: self - canvas.
        Returns: 1600.
        """
        print(f"self={self}")
        result = 1600
        print(result)
        return result

    def winfo_height(self):
        """Report the fake height.

        Parameters: self - canvas.
        Returns: 900.
        """
        print(f"self={self}")
        result = 900
        print(result)
        return result

    def __getattr__(self, name):
        """Swallow drawing calls.

        Parameters: self - canvas; name - drawing method name.
        Returns: a no-op callable for create_* methods.
        """
        print(f"self={self} name={name}")
        if name.startswith("create_"):
            result = lambda *args, **kwargs: None
        else:
            raise AttributeError(name)
        print(result)
        return result


def _load_afk_module(name):
    """Load the AFK indicator module under a unique name.

    Parameters: name - module name for the import spec.
    Returns: the loaded module.
    """
    print(f"name={name}")
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


def _bg_canvas_spy():
    """Create a canvas spy recording Canvas constructor kwargs and configure calls.

    Parameters: none.
    Returns: (canvas, created, make_canvas) where created holds the constructor kwargs.
    """
    print("parameters=none")
    created = {}

    class Canvas(_ManualCanvas):
        """Recording canvas capturing configure calls."""

        def __init__(self):
            """Create the recording canvas.

            Parameters: self - canvas instance.
            Returns: None.
            """
            print(f"self={object.__repr__(self)}")
            super().__init__()
            self.configured = []
            print(None)

        def configure(self, **kwargs):
            """Record a configure call.

            Parameters: self - canvas; kwargs - options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            self.configured.append(kwargs)
            print(None)

    def make_canvas(*args, **kwargs):
        """Return the spy canvas while recording constructor kwargs.

        Parameters: args - positional constructor args; kwargs - constructor options.
        Returns: the spy canvas.
        """
        print(f"args={args} kwargs={kwargs}")
        created["kwargs"] = kwargs
        return canvas

    canvas = Canvas()
    result = canvas, created, make_canvas
    print(result)
    return result


def _load_indicator_with_stubbed_tk(name):
    """Load acc_afk_indicator; tests/stubs supplies tkinter when it is not installed.

    Parameters: name - module name for importlib.
    Returns: the loaded module.
    """
    print(f"name={name}")
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


def _install_fake_command(directory, name, body):
    """Install an isolated Python command for public native-boundary tests.

    Parameters: directory - temporary command directory; name - executable name; body - Python source without a shebang.
    Returns: the executable path.
    """
    print(f"directory={directory} name={name} body_chars={len(body)}")
    path = directory / name
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(0o755)
    print(path)
    return path


def _install_fake_mute_command(directory, state):
    """Install a pactl fake whose mute state changes through an isolated file.

    Parameters: directory - temporary command directory; state - mute-state file read by the fake.
    Returns: the fake pactl path.
    """
    print(f"directory={directory} state={state}")
    body = rf"""import os, sys
assert sys.argv[1:] == ["get-sink-mute", "@DEFAULT_SINK@"]
assert os.environ.get("LC_ALL") == "C"
with open({str(state)!r}, encoding="utf-8") as stream:
    muted = stream.read()
if muted == "missing":
    sys.exit(1)
os.write(1, b"Mute: yes\n" if muted == "yes" else b"Mute: no\n")
"""
    result = _install_fake_command(directory, "pactl", body)
    print(result)
    return result


def _status_launcher():
    """Extract the exact launcher body written by the installer.

    Parameters: none.
    Returns: the hotkey Bash script.
    """
    print("parameters=none")
    installer = (SCRIPT.parents[1] / "lib/afk_indicator.sh").read_text()
    launcher = installer.split('tee "$bin_dir/acc-afk-status"')[1].split("\n", 1)[1].split("\nEOF")[0]
    print(launcher)
    return launcher
