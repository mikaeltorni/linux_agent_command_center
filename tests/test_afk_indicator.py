"""Public checks for the AFK status indicator."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "acc_afk_indicator.py"


def test_status_snapshot_is_visible(tmp_path):
    """Show published agent identity and phase.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
        {"tmux_name": "acc-two", "phase": "DONE", "kind": "grok"},
    ]}))
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "acc-one" in result.stdout and "RUNNING" in result.stdout
    assert "acc-two" in result.stdout and "DONE" in result.stdout
    print(None)


def test_missing_snapshot_is_explained(tmp_path):
    """Show an empty state when the tracker has not published a snapshot.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "No agents" in result.stdout
    print(None)


def test_idle_window_appears_and_hides(monkeypatch, tmp_path):
    """Show and hide the indicator as desktop idle time changes.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("acc_afk_indicator", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    events = []
    idle = iter([301000, 500])

    class Window:
        """Minimal window exercising the public watcher."""
        def __init__(self):
            """Create a test window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={object.__repr__(self)}")
            self.calls = 0
            print(None)
        def attributes(self, name, value):
            """Configure the window.
            Parameters: self - window; name - attribute; value - attribute value.
            Returns: None.
            """
            print(f"self={self} name={name} value={value}")
            events.append((name, value))
            print(None)
        def withdraw(self):
            """Hide the window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            events.append("hide")
            print(None)
        def deiconify(self):
            """Show the window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            events.append("show")
            print(None)
        def after(self, delay, callback):
            """Run the next simulated polling tick.
            Parameters: self - window; delay - milliseconds; callback - tick.
            Returns: None.
            """
            print(f"self={self} delay={delay} callback={callback}")
            self.calls += 1
            if self.calls < 2:
                callback()
            print(None)
        def mainloop(self):
            """Finish the simulated event loop.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
            print(None)
    class Label:
        """Minimal status label."""
        def __init__(self, *args, **kwargs):
            """Create the test label.
            Parameters: self - label; args - positional values; kwargs - options.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} args={args} kwargs={kwargs}")
            print(None)
        def pack(self, **kwargs):
            """Pack the label.
            Parameters: self - label instance; kwargs - packing options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            print(None)
        def config(self, **kwargs):
            """Update the label.
            Parameters: self - label instance; kwargs - options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            print(None)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=Window, Label=Label))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    module.watch()
    assert events == [("-fullscreen", True), ("-topmost", True), "hide", "show", "hide"]
    print(None)


def test_status_contains_published_context(tmp_path):
    """Include project, kind and activity alongside each agent's phase.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "project_path": "/work/project", "last_activity_ago": "2m"}]}))
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "acc-one: RUNNING · codex · /work/project · 2m" in result.stdout
    print(None)


def test_installer_lists_selectable_default_component():
    """Expose a separately selectable AFK component enabled by default.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    root = SCRIPT.parent.parent
    result = subprocess.run(["bash", str(root / "install.sh"), "--list-components"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    rows = [line.split("\t") for line in result.stdout.splitlines() if line.startswith("afk_indicator\t")]
    assert len(rows) == 1 and rows[0][2] == "on", result.stdout
    print(None)


def test_installer_uses_the_interpreter_it_checks(tmp_path):
    """Use the same Tk-capable Python for the service and dependency check.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = SCRIPT.parent.parent
    command = r'''source "$1/lib/afk_indicator.sh"
TARGET_HOME="$2"; SCRIPT_DIR="$1"
run_as_target() { "$@"; }
systemctl() { :; }
msg() { :; }
note_sudo_required() { :; }
configure_afk_indicator
'''
    result = subprocess.run(["bash", "-c", command, "test", str(root), str(tmp_path)], env={**os.environ, "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin"}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    unit = (tmp_path / ".config/systemd/user/acc-afk-indicator.service").read_text()
    assert f"ExecStart={Path(sys.executable).parent / 'python3'} " in unit
    print(None)
