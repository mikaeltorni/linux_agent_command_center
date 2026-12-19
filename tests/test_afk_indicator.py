"""Public checks for the AFK status indicator."""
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
    print(None)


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


def test_idle_window_appears_and_hides(monkeypatch, tmp_path, capsys):
    """Show and hide the indicator as desktop idle time changes.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state; capsys - captured output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("acc_afk_indicator", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    events = []
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10, "private_setting": "DO_NOT_EXPOSE"}))
    idle = iter([11000, 500])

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
        def overrideredirect(self, value):
            """Keep the display independent of window-manager placement.
            Parameters: self - window instance; value - override flag.
            Returns: None.
            """
            print(f"self={self} value={value}")
            print(None)
        def geometry(self, value):
            """Place the window on the chosen monitor.
            Parameters: self - window; value - geometry string.
            Returns: None.
            """
            print(f"self={self} value={value}")
            events.append(("geometry", value))
            print(None)
        def attributes(self, name, value):
            """Configure the window.
            Parameters: self - window; name - attribute; value - attribute value.
            Returns: None.
            """
            print(f"self={self} name={name} value={value}")
            events.append((name, value))
            print(None)
        def lift(self):
            """Raise the idle overlay above other windows.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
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
        def update_idletasks(self):
            """Lay out the test window.
            Parameters: self - window instance.
            Returns: None.
            """
            print(f"self={self}")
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
        def configure(self, **kwargs):
            """Update the label through the Canvas-style alias.
            Parameters: self - label instance; kwargs - options.
            Returns: None.
            """
            print(f"self={self} kwargs={kwargs}")
            self.config(**kwargs)
            print(None)
        def bind(self, sequence, handler):
            """Accept event bindings from the watcher.
            Parameters: self - label instance; sequence - event pattern; handler - callback.
            Returns: None.
            """
            print(f"self={self} sequence={sequence} handler={handler}")
            print(None)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=Window, Canvas=Label))
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "primary_geometry", lambda: "3840x2160+0+2160")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    module.watch()
    assert events == ["hide", ("-topmost", True), ("geometry", "3456x1944+192+2268"), "show", ("-alpha", 0.8), "hide"]
    assert "DO_NOT_EXPOSE" not in capsys.readouterr().out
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
    command = r'''source "$1/lib/acc_hotkeys.sh"
# Never touch the real GNOME keybinding store from a test: stub the slot
# registration after sourcing the pure path helpers.
acc_hotkey_register() { :; }
acc_hotkey_unregister() { :; }
source "$1/lib/afk_indicator.sh"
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
    assert (tmp_path / ".local/share/acc-afk-icons/codex.png").is_file()
    assert (tmp_path / ".local/share/acc-afk-icons/claude.png").is_file()
    print(None)


def test_afk_time_command_and_help(tmp_path):
    """Configure and reset the timeout through the dispatcher and discover help.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPT.parent / "codex-agent-tracker"
    env = {**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}
    for arguments, expected in [(["afk-time"], "300"), (["afk-time", "45"], "45"), (["afk-time"], "45"), (["afk-time", "--clear"], "300"), (["help", "afk-time"], "afk-time")]:
        result = subprocess.run([sys.executable, str(tracker), *arguments], env=env, capture_output=True, text=True)
        assert result.returncode == 0 and expected in result.stdout, (arguments, result.stderr, result.stdout)
    for arguments in (["afk-time", "0"], ["afk-time", "invalid"], ["afk-time", "1", "2"]):
        result = subprocess.run([sys.executable, str(tracker), *arguments], env=env, capture_output=True, text=True)
        assert result.returncode != 0, arguments
    result = subprocess.run([sys.executable, str(tracker), "afk-time"], env=env, capture_output=True, text=True)
    assert "300" in result.stdout
    print(None)



def test_afk_time_muted_override(tmp_path):
    """Set, read, reject, and clear the muted override through the public CLI.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPT.parent / "codex-agent-tracker"
    env = {**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}
    cases = [
        (["afk-time", "10800"], 0, "AFK timeout: 10800 seconds"),
        (["afk-time", "--muted"], 0, "AFK timeout while muted: 10800 seconds"),
        (["afk-time", "--muted", "300"], 0, "AFK timeout while muted: 300 seconds"),
        (["at", "--muted", "0"], 2, "AFK timeout must be a positive number of seconds"),
        (["at", "--muted", "invalid"], 2, "invalid int value"),
        (["at", "--muted", "1", "--clear"], 2, "not allowed with"),
        (["at", "--muted"], 0, "AFK timeout while muted: 300 seconds"),
        (["at"], 0, "AFK timeout: 10800 seconds"),
        (["afk-time", "--muted", "--clear"], 0, "AFK timeout while muted: 10800 seconds"),
        (["help", "afk-time"], 0, "--muted"),
        (["help", "at"], 0, "--muted"),
    ]
    for arguments, exit_code, expected in cases:
        result = subprocess.run([sys.executable, str(tracker), *arguments], env=env, capture_output=True, text=True)
        assert result.returncode == exit_code and expected in result.stdout + result.stderr, (arguments, result.stderr)
    print(None)


def test_environment_command_registry_updates_help(monkeypatch):
    """List newly registered environment controls automatically in help.

    Parameters: monkeypatch - isolated import path adjustment.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    loader = SourceFileLoader("afk_tracker_registry", str(SCRIPT.parent / "codex-agent-tracker"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    from acc_help import render_reference
    parser = tracker._build_parser()
    sub = next(action for action in parser._actions if hasattr(action, "choices") and isinstance(action.choices, dict))
    registry = tracker.EnvironmentCommands(sub)
    registry.add("sample-environment-setting", "sample setting for tests", lambda args: 0)
    result = render_reference(parser, tracker.AGENT_TYPES, topic="env")
    assert "afk-time" in result
    assert "sample-environment-setting" in result and "sample setting for tests" in result
    print(None)


def test_afk_time_does_not_print_unrelated_settings(tmp_path):
    """Keep unrelated settings out of timeout command output.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "settings.json").write_text(json.dumps({"private_setting": "DO_NOT_EXPOSE", "afk_timeout_seconds": 20}))
    result = subprocess.run([sys.executable, str(SCRIPT.parent / "codex-agent-tracker"), "afk-time"], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0
    assert "20 seconds" in result.stdout
    assert "DO_NOT_EXPOSE" not in result.stdout + result.stderr
    print(None)


def test_primary_monitor_geometry(monkeypatch):
    """Place the indicator on the primary monitor rather than the origin screen.

    Parameters: monkeypatch - isolated command response.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_geometry", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.subprocess, "check_output", lambda *args, **kwargs: "DP-0 connected 3840x2160+0+0\nDP-4 connected primary 3840x2160+0+2160\n")
    assert module.primary_geometry() == "3840x2160+0+2160"
    print(None)


def test_short_afk_command_and_help(tmp_path):
    """Set, query, reset and describe AFK delay with its short command.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPT.parent / "codex-agent-tracker"
    env = {**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}
    for args, expected in [(["at", "10"], "10 seconds"), (["afk-time"], "10 seconds"), (["at"], "10 seconds"), (["at", "--clear"], "300 seconds"), (["help", "at"], "AFK"), (["help", "env"], "at")]:
        result = subprocess.run([sys.executable, str(tracker), *args], env=env, capture_output=True, text=True)
        assert result.returncode == 0 and expected in result.stdout, (args, result.stdout, result.stderr)
    for args in (["at", "0"], ["at", "bad"], ["at", "1", "2"]):
        result = subprocess.run([sys.executable, str(tracker), *args], env=env, capture_output=True, text=True)
        assert result.returncode != 0, args
    result = subprocess.run([sys.executable, str(tracker), "at"], env=env, capture_output=True, text=True)
    assert "300 seconds" in result.stdout
    print(None)


def test_setting_shorthands_forward_to_existing_controls(tmp_path):
    """Preserve setting behavior and describe each short command.

    Parameters: tmp_path - isolated home and state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPT.parent / "codex-agent-tracker"
    bindir = tmp_path / ".local/bin"
    bindir.mkdir(parents=True)
    tts = bindir / "agent-tts"
    tts.write_text('#!/bin/sh\nprintf "tts:%s\\n" "$*"\n')
    tts.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path / "state")}
    for args, expected in [(["sp", "1.5"], "tts:speed 1.5"), (["vol", "80"], "tts:volume 80"), (["sil", "status"], "tts:silent status"), (["gd", "off"], "goal default: off"), (["goal-default"], "goal default: off"), (["gd", "on"], "goal default: on")]:
        result = subprocess.run([sys.executable, str(tracker), *args], env=env, capture_output=True, text=True)
        assert result.returncode == 0 and expected in result.stdout, (args, result.stdout, result.stderr)
    for name, description in [("at", "AFK"), ("sp", "speed"), ("vol", "volume"), ("sil", "mute"), ("gd", "goal")]:
        result = subprocess.run([sys.executable, str(tracker), "help", name], env=env, capture_output=True, text=True)
        assert result.returncode == 0 and description.lower() in result.stdout.lower(), (name, result.stdout)
        result = subprocess.run([sys.executable, str(tracker), "help", "env"], env=env, capture_output=True, text=True)
        assert f"{name} —" in result.stdout, (name, result.stdout)
    print(None)


def test_short_commands_are_installed_as_frontends():
    """Install short setting names through the shared dispatcher wrapper loop.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (SCRIPT.parent.parent / "lib/codex_agent_tracker.sh").read_text()
    assert 'at sp vol sil gd)' in source
    print(None)


def test_watcher_draws_detailed_agent_cards(monkeypatch, tmp_path):
    """Render separate agent cards with status, identity and activity details.

    Parameters: monkeypatch - isolated desktop and idle probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_card_ui", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-alpha", "phase": "RUNNING", "kind": "codex", "project_path": "/work/alpha", "last_activity_ago": "2m"},
        {"tmux_name": "acc-beta", "phase": "RUNNING", "kind": "grok", "project_path": "/work/beta", "last_activity_ago": "5m"},
    ]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("codex", "alpha", "grok", "beta"):
        assert expected.lower() in texts.lower(), (expected, texts)
    assert canvas.create_rectangle.call_count >= 2
    print(None)


def test_watcher_draws_category_badges_on_agent_cards(monkeypatch, tmp_path):
    """Draw the task category in its category color at each card's top-right corner.

    The badge uses the same category data as the bottom taskbar logo tint and
    never shows the old workspace label. An invalid published color falls back
    to the shared palette, and an uncategorized card gets no badge.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_categories", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    sessions = [
        ("Build feature", "feature", "4ade80", "#4ade80"),
        ("Fix crash", "bugfix", "f87171", "#f87171"),
        ("Tune config", "config", "bogus", "#fbbf24"),
        ("Uncategorized task", None, None, None),
    ]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": f"acc-{index}", "phase": "RUNNING", "kind": "codex"}
        for index in range(len(sessions))
    ]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [
        {"tmux_name": f"acc-{index}", "workspace": 5, "title": title,
         "model": "gpt-test", "branch": "feat/demo",
         **({"category": category, "category_color": color} if category else {})}
        for index, (title, category, color, _) in enumerate(sessions)
    ]}]}))
    module.watch()
    calls = canvas.create_text.call_args_list
    labels = {call.kwargs.get("text"): call for call in calls}
    assert "WORKSPACE 5" not in labels and "UNASSIGNED WORKSPACE" not in labels
    assert "1 ACTIVE" not in labels
    for workspace_label in ("W4", "W5", "W9", "W?"):
        assert workspace_label not in labels
    for title, category, _, expected_color in sessions[:3]:
        badge = labels[category.upper()]
        name = labels[title]
        assert badge.kwargs["anchor"] == "ne"
        assert badge.kwargs["fill"] == expected_color
        assert badge.args[1] == name.args[1]
        assert badge.args[0] > name.args[0] + name.kwargs["width"]
    assert "Uncategorized task" in labels
    assert any("gpt-test" in label and "feat/demo" in label for label in labels)
    print(None)


def test_afk_watcher_displays_codex_rate_status(monkeypatch, tmp_path):
    """Show each Codex account's observed 5-hour and weekly remaining limits.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_rate_status", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker/agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agentic-cli-status/status.json"
    status.parent.mkdir()
    status.write_text(json.dumps({"clis":{"codex":{"instances":[{"id":1,"windows":[{"label":"5h","used_percent":20},{"label":"week","used_percent":60}]}]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("Codex", "5h", "80%", "week", "40%"):
        assert expected.lower() in texts.lower(), (expected, texts)
    print(None)


def test_afk_shows_observed_rate_for_each_running_codex_account(monkeypatch, tmp_path):
    """Render projected depletion or the measured zero-rate outcome for running accounts.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - isolated tracker and poller state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_active_rate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1200
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2000x1333+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    now = 1795600987
    monkeypatch.setattr(module.time, "time", lambda: now)

    running = {"kind": "codex", "phase": "RUNNING", "run_active": True}
    entries = [
        {**running, "codex_instance": "1", "title": "Waiting for background terminal"},
        {"kind": "codex", "phase": "DONE", "codex_instance": "1"},
        {**running, "codex_instance": "2"},
        {"kind": "codex", "phase": "RATE", "codex_instance": "3",
         "queued_reset_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
        {**running, "kind": "grok", "codex_instance": "3"},
        {**running, "codex_instance": "4"},
        {**running, "codex_instance": "5"},
    ]
    tracker = tmp_path / "agent_status_snapshot.json"
    tracker.write_text(json.dumps({"entries": entries}))
    usage = {"label": "5h", "used_percent": 82, "resets_at": now + 14400}
    flat = {"exhaustion_state": "flat", "exhaustion_valid_until": now + 30}
    projected = {"exhaustion_state": "active", "exhaustion_at": now + 1800,
                 "exhaustion_valid_until": now + 30}
    poller = tmp_path / "agentic-cli-status/status.json"
    poller.parent.mkdir()
    poller.write_text(json.dumps({"clis": {"codex": {"instances": [
        {"id": 1, "windows": [{**usage, **flat}]},
        {"id": 2, "windows": [{**usage, **projected}]},
        {"id": 3, "windows": [{**usage, **flat}]},
        {"id": 4, "windows": [{**usage, **flat, "exhaustion_valid_until": now}]},
        {"id": 5, "stale": True, "windows": [{**usage, **flat}]},
    ]}}}))

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    module.main()
    calls = canvas.create_text.call_args_list
    expected = {
        "CX1": "Observed rate · 0%/h · no depletion",
        "CX2": "Projected limit",
        "CX3": None,
        "CX4": "Observed rate · estimating",
        "CX5": "Observed rate · unavailable",
    }
    for account, rate in expected.items():
        account_label = next(call for call in calls if call.kwargs.get("text") == account)
        row_text = [str(call.kwargs.get("text", "")) for call in calls
                    if call.args[1] == account_label.args[1]
                    and call.kwargs.get("text") != account
                    and not str(call.kwargs.get("text", "")).startswith("5h ")]
        if rate is None:
            assert not row_text, (account, row_text)
        else:
            assert any(text.startswith(rate) for text in row_text), (account, row_text)
        if account == "CX2":
            assert any("30:00" in text for text in row_text), (account, row_text)

    entries[0]["phase"] = "DONE"
    tracker.write_text(json.dumps({"entries": entries}))
    canvas.create_text.reset_mock()
    window.after.call_args.args[1]()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert all(not text.startswith("Observed rate · 0%/h") for text in texts)
    assert any(text.startswith("Projected limit") for text in texts)
    print(None)


def test_afk_estimated_rate_time_shares_each_instance_row(monkeypatch, tmp_path):
    """Draw each account's projected rate time on the same row as its quota windows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_same_row_rate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1200
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2000x1333+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex"}]}))
    now = 1795600987
    monkeypatch.setattr(module.time, "time", lambda: now)
    five_hour = {"label": "5h", "used_percent": 40, "resets_at": now + 10800,
                 "exhaustion_state": "active", "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30}
    weekly = {"label": "week", "used_percent": 60, "resets_at": now + 86400}
    status = {"clis": {"codex": {"instances": [
        {"id": index, "windows": [dict(five_hour), dict(weekly)]} for index in (1, 2, 3)
    ]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    scale = 1800 / 1600
    labels = [next(call for call in calls if call.kwargs.get("text") == f"CX{index}") for index in (1, 2, 3)]
    for index, label in enumerate(labels, 1):
        row_calls = [call for call in calls if call.args[1] == label.args[1]]
        summaries = [call for call in row_calls if str(call.kwargs.get("text", "")).startswith("5h ")]
        rates = [call for call in row_calls if str(call.kwargs.get("text", "")).startswith("Projected limit")]
        assert len(summaries) == 1 and len(rates) == 1, (index, [call.kwargs.get("text") for call in row_calls])
        assert rates[0].args[0] > summaries[0].args[0], (index, rates[0].args, summaries[0].args)
        assert datetime.fromtimestamp(now + 3600).strftime("%H:%M") in rates[0].kwargs["text"], rates[0]
        assert not any(call.args[1] == label.args[1] + 21 * scale for call in calls), index
    assert abs(labels[1].args[1] - labels[0].args[1] - 26 * scale) < 1e-9, labels
    assert abs(labels[2].args[1] - labels[1].args[1] - 26 * scale) < 1e-9, labels
    panel = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#101f2d")
    assert abs(panel.args[3] - (134 + 26 * 3) * scale) < 1e-9, panel
    print(None)


def test_afk_forecasts_are_visible_without_hover(monkeypatch, tmp_path):
    """Display measured before-reset and after-reset projections without interaction.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker/agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agentic-cli-status/status.json"
    status.parent.mkdir()
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status.write_text(json.dumps({"clis": {"codex": {"instances": [
        {"id": 1, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 20, "resets_at": now + 7200, "exhaustion_state": "active",
             "exhaustion_at": now + 480, "exhaustion_valid_until": now + 30},
            {"label": "week", "used_percent": 60, "resets_at": now + 10800, "exhaustion_state": "after_reset",
             "exhaustion_at": now + 14400, "exhaustion_valid_until": now + 30},
        ]},
    ]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert texts.count("Projected limit") == 2 and "before reset" in texts and "after reset" in texts, texts
    print(None)


def test_watcher_tracks_primary_monitor_changes(monkeypatch, tmp_path):
    """Reposition the visible display when the primary monitor changes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock, call
    spec = importlib.util.spec_from_file_location("afk_primary", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window, canvas = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    ticks = []
    def next_tick(delay, callback):
        """Run one further simulated poll.

        Parameters: delay - poll interval; callback - scheduled poll.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        ticks.append(delay)
        if len(ticks) == 1:
            callback()
        print(None)
    window.after.side_effect = next_tick
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monitors = iter(["1920x1080+0+0", "1280x1024+1920+0"])
    monkeypatch.setattr(module, "primary_geometry", lambda: next(monitors))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    window.overrideredirect.assert_called_once_with(True)
    assert window.lift.call_count >= 2
    assert call("1152x922+1984+51") in window.geometry.call_args_list
    print(None)


def test_workspace_cards_fit_the_primary_display(monkeypatch, tmp_path):
    """Fit long titles beside their category badges within the window.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_fit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 3456
    canvas.winfo_height.return_value = 1944
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "3840x2160+0+2160")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agents = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex"} for i in range(10)]
    categories = ["feature", "bugfix", "docs", "config", "query", "refactor", "test", "prompt", "other", "feature"]
    palette = {"feature": "4ade80", "bugfix": "f87171", "docs": "60a5fa", "query": "22d3ee", "config": "fbbf24",
               "refactor": "c084fc", "test": "f472b6", "prompt": "2dd4bf", "other": "cbd5e1"}
    bar = [{"tmux_name": f"agent-{i}", "workspace": 4 if i < 3 else 5 if i < 8 else 0,
            "title": "A long agent task name that must not overlap the status line",
            "category": categories[i], "category_color": palette[categories[i]]} for i in range(10)]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": agents}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": bar}]}))
    module.watch()
    cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
    assert len(cards) == 10
    assert max(call.args[3] for call in cards) <= 1944
    titles = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text", "").startswith("A long agent")]
    badges = [call for call in canvas.create_text.call_args_list
              if call.kwargs.get("anchor") == "ne" and call.kwargs.get("text") in {c.upper() for c in categories}]
    assert len(titles) == len(badges) == len(cards)
    for title, badge, card in zip(titles, badges, cards):
        assert title.kwargs["text"].endswith("…")
        assert title.args[0] + title.kwargs["width"] < badge.args[0] < card.args[2]
    print(None)


def test_afk_explains_missing_codex_limits(monkeypatch, tmp_path):
    """Keep a visible unavailable state when the rate-limit poller has no data.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_missing_limits", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "Codex limits unavailable" in texts
    print(None)


def test_watcher_shows_only_running_sessions(monkeypatch, tmp_path):
    """Filter completed and non-running sessions from the AFK workspace view.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_running_only", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "active-work", "phase": "RUNNING", "kind": "codex"},
        {"tmux_name": "finished-work", "phase": "DONE", "kind": "codex"},
        {"tmux_name": "stopped-work", "phase": "STOPPED", "kind": "codex"},
        {"tmux_name": "waiting-work", "phase": "WAITING", "kind": "codex"},
        {"tmux_name": "unknown-work", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "active-work", "title": "Active work"}]}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "Active work" in texts and "W?" not in texts
    assert "AGENTS TRACKED" not in texts
    assert any(call.kwargs.get("anchor") == "ne" and ":" in str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for excluded in ("finished-work", "stopped-work", "waiting-work", "unknown-work"):
        assert excluded not in texts, (excluded, texts)
    assert "Codex limits unavailable" in texts
    print(None)


def test_watcher_empty_state_when_all_sessions_finished(monkeypatch, tmp_path):
    """Keep the window hidden when every recorded session has finished.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_empty_running", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name":"finished-work", "phase":"DONE"}]}))
    module.watch()
    window.deiconify.assert_not_called()
    canvas.create_text.assert_not_called()
    print(None)


def test_watcher_shows_workflow_progress_and_estimated_time(monkeypatch, tmp_path):
    """Show published workflow progress and estimates for running sessions.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_progress", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "task_time_estimate": {"status": "estimated", "remaining_seconds": 720}},
        {"tmux_name": "acc-two", "phase": "RUNNING", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [
        {"tmux_name": "acc-one", "workspace": 2, "workflow": {"available": True, "label": "Write code", "completed": 3, "total": 8, "fraction": 0.375}},
        {"tmux_name": "acc-two", "workspace": 2, "workflow": {"available": False, "label": "Awaiting plan"}}]}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("Write code", "3 / 8", "12m", "Awaiting plan", "estimating"):
        assert expected.lower() in texts.lower(), (expected, texts)
    print(None)


def test_progress_rejects_unusable_published_estimates():
    """Avoid presenting malformed or unavailable values as real estimates.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_bad_progress", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for row in ({}, {"workflow": {"available": True, "label": "Plan", "completed": 5, "total": 0}, "task_time_estimate": {"status": "estimated", "remaining_seconds": -4}}, {"task_time_estimate": {"status": "estimating", "remaining_seconds": 90}}):
        label, fraction, estimate = module.session_progress(row)
        assert fraction is None and estimate == "Estimating time", row
    print(None)


def test_afk_workflow_bar_matches_terminal_segments(monkeypatch, tmp_path):
    """Render phase-colored, active and pending segments across a wider bar.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_segments", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name":"running", "phase":"RUNNING"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"running", "workspace":1, "workflow":{"available":True, "label":"Write code", "completed":2, "total":4, "segments":[
        {"phase":"Establish worktree", "status":"complete"}, {"phase":"Plan", "status":"complete"}, {"phase":"Write code", "status":"in_progress"}, {"phase":"Write documentation", "status":"pending"}]}}]}]}))
    module.watch()
    rectangles = canvas.create_rectangle.call_args_list
    fills = {call.kwargs.get("fill") for call in rectangles}
    assert {"#5ca8ff", "#ae81ff", "#ffc64f", "#303440"}.issubset(fills), fills
    bars = [call for call in rectangles if call.kwargs.get("fill") in {"#5ca8ff", "#ae81ff", "#ffc64f", "#303440"}]
    assert all(call.args[3] - call.args[1] >= 8 for call in bars)
    print(None)


def test_afk_shows_neutral_bar_while_plan_is_unavailable(monkeypatch, tmp_path):
    """Show a neutral workflow track while an active session awaits its plan.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_awaiting_plan", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"running", "phase":"RUNNING"}]}))
    module.watch()
    tracks = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#303440"]
    assert len(tracks) == 1 and tracks[0].args[2] - tracks[0].args[0] > 300
    print(None)


def test_afk_bar_distinguishes_phase_and_feature_boundaries(monkeypatch, tmp_path):
    """Use larger gaps between phases and features than between their steps.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_bar_spacing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"running", "phase":"RUNNING"}]}))
    workflow = {"available":True, "label":"Write code", "completed":1, "total":4, "segments":[
        {"phase":"Write code", "feature":"F1", "status":"complete"},
        {"phase":"Write code", "feature":"F1", "status":"in_progress"},
        {"phase":"Write code", "feature":"F2", "status":"pending"},
        {"phase":"Write documentation", "status":"pending"}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"running", "workflow":workflow}]}]}))
    module.watch()
    bars = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") in {"#37d3be", "#ffc64f", "#303440"}]
    gaps = [bars[index + 1].args[0] - bars[index].args[2] for index in range(len(bars) - 1)]
    assert len(bars) == 4 and gaps[0] < gaps[1] < gaps[2], gaps
    print(None)


def test_dense_workflow_segments_remain_inside_track():
    """Keep every dense-plan block within a narrow available bar.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_dense_segments", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    workflow = {"segments": [{"phase":"Write code", "feature": f"F{i}", "status":"pending"} for i in range(50)]}
    for width in (20, 100, 500):
        blocks = module.workflow_segments(workflow, width)
        assert len(blocks) == 50, width
        assert all(0 <= start <= end <= width for start, end, color in blocks), width
    print(None)


def test_watcher_uses_actual_model_instead_of_spoken_name(monkeypatch, tmp_path):
    """Display the actual session model rather than the speech pronunciation.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_model_labels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"active", "phase":"RUNNING", "kind":"codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"active", "model":"GPT 6 point 1 Terra"}]}]}))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions":{"a":{"tmux_name":"active", "kind":"codex", "observed_model":"gpt-6.1-terra", "launch_command":["codex", "-m", "gpt-6-luna"]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "GPT-6.1 Terra" in texts and "point 1" not in texts, texts
    print(None)


def test_model_label_fallbacks(tmp_path):
    """Retain launch selections and map known speech names without exposing prompts.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_model_fallbacks", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"sessions":{"1":{"tmux_name":"one", "launch_command":["codex", "-m", "gpt-6.1-terra", "private prompt"]}}}))
    assert module.read_session_metadata(path, {"one"}) == ({"one": "gpt-6.1-terra"}, {})
    assert module.display_model("codex", "GPT 6 point 1 Terra") == "GPT-6.1 Terra"
    assert module.display_model("codex", "unknown/vendor") == "unknown/vendor"
    assert module.read_session_metadata(tmp_path / "missing", {"one"}) == ({}, {})
    print(None)


def test_afk_cards_display_gpt_6_3_astra():
    """Resolve the new GPT-6.3 Astra model and pane labels on AFK cards.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_astra_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.display_model("codex", "gpt-6.3-astra") == "GPT-6.3 Astra"
    assert module.display_model("codex", "astra") == "GPT-6.3 Astra"
    assert module.display_model("codex", "GPT-6.3-Astra") == "GPT-6.3 Astra"
    snapshot = {"entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}]}
    bar = {"providers": [{"agents": [{"tmux_name": "acc-one"}]}], "codex_instance_count": 1}
    result = module.workspace_snapshot(snapshot, bar, {"acc-one": "gpt-6.3-astra"}, {})
    assert result["entries"][0]["model"] == "GPT-6.3 Astra", result
    print(None)


def test_watcher_shows_elapsed_run_time_without_last_activity(monkeypatch, tmp_path):
    """Show running duration without the redundant last activity indicator.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_elapsed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    started = (datetime.now(timezone.utc) - timedelta(seconds=125)).isoformat()
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"active", "phase":"RUNNING", "run_started_at":started, "last_activity_ago":"15s ago"}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "2m" in texts, texts
    assert "running" not in texts.lower(), texts
    assert "last activity" not in texts.lower(), texts
    assert "15s ago" not in texts, texts
    print(None)


def test_elapsed_run_time_handles_invalid_and_future_values():
    """Avoid fabricating a running duration for invalid or future start times.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_run_time", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for value in (None, "not-a-time", "2026-01-01T00:00:00", (now + timedelta(seconds=30)).isoformat()):
        assert module.elapsed_run_time(value, now) is None, value
    assert module.elapsed_run_time((now - timedelta(seconds=3725)).isoformat(), now) == "1h 02m"
    print(None)


def test_visibility_follows_running_agents_while_idle(monkeypatch, tmp_path):
    """Show only while idle and an agent is running, hiding when either changes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_active_visibility", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    window, canvas = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    readings = iter([400000, 400000, 400000, 400000, 0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(readings))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    states = iter(["RUNNING", "DONE", "RUNNING", "RUNNING"])
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"DONE", "tmux_name":"agent"}]}))
    def next_tick(delay, callback):
        """Apply the next session state and execute its scheduled poll.

        Parameters: delay - timer interval; callback - next poll.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        phase = next(states, None)
        if phase is not None:
            (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":phase, "tmux_name":"agent"}]}))
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    assert window.deiconify.call_count == 2
    assert window.withdraw.call_count == 3
    print(None)


def test_missing_or_invalid_status_keeps_window_hidden(monkeypatch, tmp_path):
    """Fail closed when no usable agent status snapshot exists.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_missing_status", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    (tmp_path / "agent_status_snapshot.json").write_text("{invalid")
    module.watch()
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": []}))
    module.watch()
    window.deiconify.assert_not_called()
    print(None)


def test_grabbed_input_resets_idle_until_timeout(monkeypatch, tmp_path):
    """Keep the watcher hidden during captured input and show after inactivity.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_grabbed_input", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 30000)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    times = iter([0, 5, 12, 21, 32])
    now = [next(times)]
    monkeypatch.setattr(__import__("time"), "monotonic", lambda: now[0])
    def next_tick(delay, callback):
        """Send captured user events and advance the watcher clock.

        Parameters: delay - timer interval; callback - next polling callback.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        moment = next(times, None)
        if moment is not None:
            now[0] = moment
            if moment in (5, 12, 21):
                with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                    sender.sendto(b"activity", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    assert window.deiconify.call_count == 2
    assert window.withdraw.call_count == 2
    print(None)


def test_progress_fills_card_and_details_align_right(monkeypatch, tmp_path):
    """Use the full card as a progress field with right-aligned details.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_full_card", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "agent", "phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 720}}]}))
    workflow = {"available": True, "label": "Write code", "completed": 1, "total": 2, "segments": [{"phase": "Plan", "status": "complete"}, {"phase": "Write code", "status": "in_progress"}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "agent", "workflow": workflow}]}]}))
    module.watch()
    card = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235")
    fields = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("tags") == "progress-field"]
    assert len(fields) == 2
    assert all(call.args[1] == card.args[1] and call.args[3] == card.args[3] for call in fields), fields
    assert fields[0].args[0] == card.args[0] and fields[-1].args[2] == card.args[2], fields
    details = [call for call in canvas.create_text.call_args_list if "Write code" in str(call.kwargs.get("text", "")) or "12m" in str(call.kwargs.get("text", ""))]
    assert len(details) == 2 and all(call.kwargs.get("anchor") == "ne" for call in details), details
    print(None)


def test_session_cards_are_compact_and_preserve_details(monkeypatch, tmp_path):
    """Fit short session cards with progress and identity on separate rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_compact_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex", "project_path": "/work/project"} for i in range(6)]}))
    module.watch()
    cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
    assert len(cards) == 6
    assert all(call.args[3] - call.args[1] <= 165 for call in cards), cards
    assert len({call.args[1] for call in cards}) == 2
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert sum("Awaiting plan" in text for text in texts) == 6
    assert sum("Estimating time" in text for text in texts) == 6
    assert sum("project" in text for text in texts) == 6
    print(None)


def test_afk_card_shows_active_session_context(monkeypatch, tmp_path):
    """Show a short goal or prompt inside running cards only.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_context", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": "running", "phase": "RUNNING"}, {"tmux_name": "done", "phase": "DONE"}]
    agents = [{"tmux_name": "running", "session_context": {"kind": "goal", "text": "Build a useful feature with more details for the future"}}, {"tmux_name": "done", "session_context": {"kind": "prompt", "text": "PRIVATE INACTIVE PROMPT"}}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": agents}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("Build a useful feature" in text for text in texts), texts
    assert all("PRIVATE INACTIVE PROMPT" not in text for text in texts), texts
    print(None)


def test_running_cards_show_matching_provider_logos(monkeypatch, tmp_path):
    """Render the bundled Codex, Claude, and Vibe logos beside running card titles.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_logos", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    tk = MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas))
    monkeypatch.setattr(module, "tk", tk)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": "one", "phase": "RUNNING", "kind": "codex"}, {"tmux_name": "two", "phase": "RUNNING", "kind": "claude"}, {"tmux_name": "vibe-one", "phase": "RUNNING", "kind": "vibe"}, {"tmux_name": "ag-one", "phase": "RUNNING", "kind": "antigravity"}, {"tmux_name": "done", "phase": "DONE", "kind": "grok"}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    module.watch()
    files = [str(call.kwargs.get("file", "")) for call in tk.PhotoImage.call_args_list]
    assert any(path.endswith("codex.png") for path in files), files
    assert any(path.endswith("claude.png") for path in files), files
    assert any(path.endswith("vibe.png") for path in files), files
    assert any(path.endswith("antigravity.png") for path in files), files
    assert not any(path.endswith("grok.png") for path in files), files
    assert not any(path.endswith("generic.png") for path in files), files
    assert canvas.create_image.call_count == 4
    print(None)


def test_afk_installer_bundles_provider_logos():
    """Install provider artwork for clean standalone AFK setups.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    root = SCRIPT.parent.parent
    installer = (root / "lib" / "afk_indicator.sh").read_text()
    assert "assets/afk-icons" in installer and ".local/share/acc-afk-icons" in installer
    for kind in ("codex", "claude", "grok", "qwen", "openrouter", "nvidia", "opencode", "cline", "api", "vibe", "antigravity", "generic"):
        assert (root / "assets" / "afk-icons" / f"{kind}.png").is_file(), kind
    print(None)


def test_long_card_text_stays_inside_its_column(monkeypatch, tmp_path):
    """Keep long titles and branch details within narrow session cards.

    Parameters: monkeypatch - isolated desktop and font metrics; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import tkinter.font
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_text_bounds", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(tkinter.font, "Font", lambda **kwargs: MagicMock(measure=lambda value: len(value) * 12))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex", "project_path": "/work/a-really-long-project-name"} for i in range(5)]
    agents = [{"tmux_name": f"agent-{i}", "title": "A very long title that must fit the card", "branch": "master", "model": "GPT-6.1 Terra"} for i in range(5)]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": agents}]}))
    module.watch()
    texts = [call for call in canvas.create_text.call_args_list if call.kwargs.get("width")]
    assert texts
    for call in texts:
        assert len(call.kwargs["text"]) * 12 <= call.kwargs["width"], call
        assert "\n" not in call.kwargs["text"], call
    print(None)


def test_internal_session_id_is_not_visible_in_running_cards(monkeypatch, tmp_path):
    """Hide tmux identifiers even when a session has no display title.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_no_internal_id", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "acc-codex-123456789", "phase": "RUNNING", "kind": "codex"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert not any("acc-codex" in text for text in texts), texts
    assert any("codex" in text.lower() for text in texts), texts
    print(None)


def test_limit_forecasts_show_local_time_color_and_reset_difference(monkeypatch, tmp_path):
    """Compare each forecast with its own reset and color the result.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast_compare", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "observed_at": now, "windows": [
        {"label": "5h", "used_percent": 50, "resets_at": now + 10800, "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"},
        {"label": "week", "used_percent": 50, "resets_at": now + 7200, "exhaustion_state": "after_reset", "exhaustion_at": now + 10800, "exhaustion_valid_until": now + 30}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    before = next(call for call in calls if "Projected limit" in str(call.kwargs.get("text", "")) and datetime.fromtimestamp(now + 3600).strftime("%H:%M") in str(call.kwargs.get("text", "")))
    after = next(call for call in calls if "Projected limit" in str(call.kwargs.get("text", "")) and datetime.fromtimestamp(now + 10800).strftime("%H:%M") in str(call.kwargs.get("text", "")))
    assert " · 2h0m before reset" in before.kwargs["text"] and before.kwargs["fill"] == "#ff7185", before
    assert " · 1h0m after reset" in after.kwargs["text"] and after.kwargs["fill"] == "#42e68b", after
    print(None)


def test_projected_limit_line_shows_countdown_timer_in_panel_format():
    """Format the projected-limit countdown like the panel's other timers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_projected_timer", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794480000
    print(f"now={now}")
    cases = [
        (now + 3599, "59:59"),
        (now + 1800, "30:00"),
        (now + 3600, "1h0m"),
        (now + 16920, "4h42m"),
        (now + 37 * 3600, "1d13h"),
    ]
    for deadline, timer in cases:
        print(f"deadline={deadline} timer={timer}")
        window = {"exhaustion_state": "active", "exhaustion_at": deadline,
                  "exhaustion_valid_until": now + 30, "resets_at": now + 10800}
        text, color = module.quota_rate_text(window, now, False, True)
        assert text.startswith("Projected limit") and f"  ·  {timer}" in text, (deadline, text)
    window = {"exhaustion_state": "active", "exhaustion_at": now + 16920,
              "exhaustion_valid_until": now + 30}
    text, color = module.quota_rate_text(window, now, False, True)
    assert "  ·  4h42m" in text and "reset" not in text, text
    text, color = module.quota_rate_text({"exhaustion_state": "flat", "exhaustion_valid_until": now + 30}, now, False, True)
    assert text == "Observed rate · 0%/h · no depletion", text
    print(None)


def test_afk_hides_unmeasured_and_expired_limit_projections(monkeypatch, tmp_path):
    """Keep current forecasts green at reset and hide unsupported projections.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast_edges", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    measured = {"exhaustion_state": "active", "exhaustion_at": now + 3600,
                "exhaustion_valid_until": now + 30, "exhaustion_seconds": 3600}
    status = {"generated_at": now, "clis": {"codex": {"instances": [
        {"id": 1, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 40, "resets_at": now + 3600, **measured},
            {"label": "week", "used_percent": 90, "resets_at": now + 7200,
             "exhaustion_state": "idle"},
        ]},
        {"id": 2, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 80, "resets_at": now + 3600,
             **measured, "exhaustion_valid_until": now},
            {"label": "week", "used_percent": 70, "resets_at": now + 7200,
             "exhaustion_state": "estimating"},
        ]},
        {"id": 3, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 60, "resets_at": now + 3600, "exhaustion_seconds": 480},
        ]},
        {"id": 4, "stale": True, "windows": [
            {"label": "5h", "used_percent": 50, "resets_at": now + 3600, **measured},
        ]},
    ]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    texts = [str(call.kwargs.get("text", "")) for call in calls]
    projections = [call for call in calls if "Projected limit" in str(call.kwargs.get("text", ""))]
    assert len(projections) == 1, texts
    assert "00:00 at reset" in projections[0].kwargs["text"]
    assert projections[0].kwargs["fill"] == "#42e68b"
    for remaining in (60, 10, 20, 30, 40, 50):
        assert any(f"{remaining}% left" in text and "reset" in text for text in texts), texts
    assert not any("estimating rate" in text or "rate unavailable" in text for text in texts), texts
    print(None)


def test_afk_shows_both_reset_times_and_missing_values(monkeypatch, tmp_path):
    """Show distance-aware local 5h and weekly reset times without fabricating missing values.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_reset_times", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "windows": [
        {"label": "5h", "used_percent": 40, "resets_at": now + 3600},
        {"label": "week", "used_percent": 80, "resets_at": now + 345600},
        {"label": "other", "used_percent": 20, "resets_at": None}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    for label, stamp, fmt in (("5h", now + 3600, "%H:%M"), ("week", now + 345600, "%a %H:%M")):
        expected = datetime.fromtimestamp(stamp).astimezone().strftime(fmt)
        assert any(label in text and f"reset {expected}" in text for text in texts), (label, expected, texts)
    assert any("other" in text and "reset unavailable" in text for text in texts), texts
    print(None)


def test_reset_label_format_follows_remaining_distance(monkeypatch, tmp_path):
    """Render reset labels by distance: clock time under a day, weekday within a week, date beyond.

    Parameters: monkeypatch - isolated clock; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    spec = importlib.util.spec_from_file_location("afk_reset_distance", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    codex_windows = [
        {"label": "5h", "used_percent": 40, "resets_at": now + 3600},
        {"label": "day", "used_percent": 40, "resets_at": now + 86400},
        {"label": "week", "used_percent": 80, "resets_at": now + 345600},
        {"label": "edge", "used_percent": 10, "resets_at": now + 7 * 86400},
        {"label": "month", "used_percent": 4, "resets_at": now + 28 * 86400},
        {"label": "other", "used_percent": 20, "resets_at": None},
    ]
    status = {"clis": {
        "codex": {"instances": [{"id": 1, "windows": codex_windows}]},
        "vibe": {"available": True, "windows": [{"label": "month", "used_percent": 4, "resets_at": now + 28 * 86400}]},
    }}

    def local(stamp, fmt):
        """Format an epoch in the local timezone.

        Parameters: stamp - epoch seconds; fmt - strftime pattern.
        Returns: the formatted local time.
        """
        print(f"stamp={stamp} fmt={fmt}")
        result = datetime.fromtimestamp(stamp).astimezone().strftime(fmt)
        print(result)
        return result

    rows = module.codex_limit_lines(status, 1, set())
    summaries = {piece[0].split()[0]: piece[0] for piece in rows[0][2]}
    assert summaries["5h"].endswith(f"reset {local(now + 3600, '%H:%M')}"), summaries["5h"]
    assert local(now + 3600, "%a") not in summaries["5h"], summaries["5h"]
    assert summaries["day"].endswith(f"reset {local(now + 86400, '%a %H:%M')}"), summaries["day"]
    assert summaries["week"].endswith(f"reset {local(now + 345600, '%a %H:%M')}"), summaries["week"]
    assert local(now + 345600, "%d %b") not in summaries["week"], summaries["week"]
    assert summaries["edge"].endswith(f"reset {local(now + 7 * 86400, '%a %H:%M')}"), summaries["edge"]
    assert summaries["month"].endswith(f"reset {local(now + 28 * 86400, '%a %d %b %H:%M')}"), summaries["month"]
    assert "reset unavailable" in summaries["other"], summaries["other"]
    vibe = module.vibe_limit_line(status, now)
    assert vibe[0] == "Mistral Vibe", vibe
    assert vibe[2][0][0].endswith(f"reset {local(now + 28 * 86400, '%a %d %b %H:%M')}"), vibe
    print(None)


def test_limit_windows_share_each_account_row(monkeypatch, tmp_path):
    """Place 5h and weekly details side by side under one account label.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_limit_rows", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    windows = [{"label": "5h", "used_percent": 10, "resets_at": 1794483600}, {"label": "week", "used_percent": 20, "resets_at": 1794825600}]
    status = {"clis": {"codex": {"instances": [{"id": 1, "windows": windows}, {"id": 2, "windows": windows}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    labels = [call for call in calls if call.kwargs.get("text") in ("CX1", "CX2")]
    five = [call for call in calls if str(call.kwargs.get("text", "")).startswith("5h ")]
    weekly = [call for call in calls if str(call.kwargs.get("text", "")).startswith("week ")]
    assert len(labels) == len(five) == len(weekly) == 2
    for index in range(2):
        assert labels[index].args[1] == five[index].args[1] == weekly[index].args[1]
        assert labels[index].args[0] < five[index].args[0] < weekly[index].args[0]
    assert labels[0].args[1] < labels[1].args[1]
    print(None)


def test_dashboard_clock_is_large_right_aligned_and_updates(monkeypatch, tmp_path):
    """Draw the current local time with seconds on every visible refresh.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_clock", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    moments = iter([datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc), datetime(2026, 11, 12, 10, 34, 57, tzinfo=timezone.utc)])
    class Clock(datetime):
        """Provide controlled local clock ticks for the watcher."""
        @classmethod
        def now(cls, tz=None):
            """Return the next dashboard instant or a fixed run-clock instant.

            Parameters: cls - clock class; tz - optional requested timezone.
            Returns: aware current time for the requested clock.
            """
            print(f"cls={cls} tz={tz}")
            result = next(moments).astimezone() if tz is None else datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc).astimezone(tz)
            print(result)
            return result
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = [True]
    def next_tick(delay, callback):
        """Run the second scheduled refresh once.

        Parameters: delay - poll interval; callback - refresh callback.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        if callbacks:
            callbacks.pop()
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    expected = [(datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc) + timedelta(seconds=i)).astimezone().strftime("%H:%M:%S") for i in range(2)]
    clocks = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in expected]
    assert [call.kwargs["text"] for call in clocks] == expected
    assert all(call.kwargs.get("anchor") == "ne" and call.args[0] > 1400 and call.kwargs["font"][1] >= 28 for call in clocks)
    print(None)


def test_multiple_codex_instances_use_bottom_bar_labels_and_colors(monkeypatch, tmp_path):
    """Match CX account tags and colors across cards and usage rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_codex_accounts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex"} for i in (1, 2)]
    bar = {"codex_instance_count": 2, "providers": [{"agents": [{"tmux_name": f"agent-{i}", "codex_instance": i} for i in (1, 2)]}]}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar))
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"clis": {"codex": {"instances": [{"id": i, "windows": [{"label": "5h", "used_percent": 10}]} for i in (1, 2)]}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    for label, color in (("CX1", "#7ec8ff"), ("CX2", "#a856e8")):
        matches = [call for call in calls if call.kwargs.get("text") == label]
        assert len(matches) == 2 and all(call.kwargs.get("fill") == color for call in matches), matches
    print(None)


def test_pro_account_displays_weekly_forecast_without_five_hour_window(monkeypatch, tmp_path):
    """Keep Pro's weekly projection visible when no five-hour window exists.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_pro_weekly", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "windows": [
        {"label": "week", "used_percent": 45, "resets_at": now + 10800, "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("week 55% left" in text for text in texts), texts
    assert any("Projected limit" in text and datetime.fromtimestamp(now + 3600).strftime("%H:%M") in text for text in texts), texts
    print(None)


def test_weekly_forecast_is_only_shown_for_pro_per_account(monkeypatch, tmp_path):
    """Keep weekly usage and reset while restricting projections by account plan.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_plan_forecasts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 1600
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    accounts = []
    for index, plan in enumerate(("pro", "plus", "team", "enterprise", None), 1):
        weekly = {"label": "week", "used_percent": 20, "resets_at": now + 86400, "exhaustion_at": now + (index + 4) * 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
        five = {"label": "5h", "used_percent": 10, "resets_at": now + 10800, "exhaustion_at": now + 60, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
        accounts.append({"id": index, "plan": plan, "windows": [weekly] if plan == "pro" else [five, weekly]})
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"generated_at": now, "clis": {"codex": {"instances": accounts}}}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    forecasts = [text for text in texts if "Projected limit" in text]
    pro_time = datetime.fromtimestamp(now + 5 * 3600).strftime("%H:%M")
    assert len(forecasts) == 5 and any(pro_time in text for text in forecasts), forecasts
    assert sum(text.startswith("week 80% left") and "reset" in text for text in texts) == 5, texts
    for index in range(2, 6):
        omitted = datetime.fromtimestamp(now + (index + 4) * 3600).strftime("%H:%M")
        assert not any(omitted in text for text in forecasts), (index, forecasts)
    print(None)


def test_provider_logo_is_centered_on_title_at_multiple_scales(monkeypatch, tmp_path):
    """Align a compact provider mark to its title without touching the time row.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_logo_alignment", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    class Photo:
        """Track pixel dimensions through Tk image scaling."""
        def __init__(self, file):
            """Initialize a bundled image.

            Parameters: self - image; file - source filename.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} file={file}")
            self.size = 64
            print(None)
        def zoom(self, factor):
            """Apply integral enlargement.

            Parameters: self - image; factor - enlargement ratio.
            Returns: the image.
            """
            print(f"self={self} factor={factor}")
            self.size *= factor
            print(self)
            return self
        def subsample(self, factor):
            """Apply integral reduction.

            Parameters: self - image; factor - reduction ratio.
            Returns: the image.
            """
            print(f"self={self} factor={factor}")
            self.size //= factor
            print(self)
            return self
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "a", "phase": "RUNNING", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "a", "title": "Align this title"}]}]}))
    for width in (1600, 3200):
        monitor = f"{round(width / 0.9)}x2000+0+0"
        monkeypatch.setattr(module, "primary_geometry", lambda: monitor)
        canvas = MagicMock()
        canvas.winfo_width.return_value = width
        canvas.winfo_height.return_value = 1800
        monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas), PhotoImage=Photo))
        module.watch()
        logo = canvas.create_image.call_args
        title = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Align this title")
        scale = width / 1600
        assert logo.kwargs["anchor"] == "center"
        assert logo.kwargs["image"].size == 20 * scale
        assert logo.args[1] == title.args[1] + 12 * scale
        assert logo.args[0] + logo.kwargs["image"].size / 2 < title.args[0]
        assert logo.args[1] + logo.kwargs["image"].size / 2 < title.args[1] + 27 * scale
    print(None)


def test_afk_shows_shared_daily_activity_at_bottom(monkeypatch, tmp_path):
    """Render the published commits, stars, and tokens below the agent cards.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import date, datetime, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_daily_activity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "title": "Sample session"}]}))
    day = date.today().isoformat()
    (tmp_path / "daily_activity.json").write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(), "commits_24h": 9, "daily": {"commits": {day: 7}, "stars": {day: 2}, "tokens": {day: 12000}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    heading = next(call for call in calls if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
    agent = next(call for call in calls if call.kwargs.get("text") == "Sample session")
    assert heading.args[1] > agent.args[1]
    texts = [str(call.kwargs.get("text", "")) for call in calls]
    assert "DAILY ACTIVITY" not in texts, texts
    assert "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS" in texts, texts
    assert "★2" in texts and "7  12K" in texts, texts
    presence = next(call for call in calls if call.kwargs.get("tags") == "activity-presence")
    assert presence.kwargs["text"] == "0 running | 9 commits | 12K tokens | 0s total runtime | Unavailable as favourite model", texts
    assert "9 COMMITS (24H)" not in texts, texts
    assert any(text.startswith("W") and "12K" in text for text in texts), texts
    assert any(call.kwargs.get("tags") == "activity-token-meter" for call in canvas.create_rectangle.call_args_list)
    print(None)


def test_afk_presence_line_matches_discord_overlay_format(monkeypatch, tmp_path):
    """Aggregate the Discord rich presence overlay's trailing-24h stats into the same pipe-separated line.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import time
    from datetime import date, datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_presence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    today = date.today()
    yesterday = today - timedelta(days=1)
    old = today - timedelta(days=10)
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    (tmp_path / "daily_token_usage.json").write_text(json.dumps({"daily": {
        today.isoformat(): 400_000_000, yesterday.isoformat(): 270_000_000, old.isoformat(): 9_000_000_000,
    }}))
    (tmp_path / "daily_activity.json").write_text(json.dumps({
        "updated_at": stamp, "commits_24h": 4,
        "daily": {"commits": {today.isoformat(): 4}, "runtime": {today.isoformat(): {"seconds": 9000, "label": "2h30m", "color": "#78ff67"}}},
    }))
    status = {"by_note_id": {
        "a": {"phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 120}},
        "b": {"phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 0}},
        "c": {"phase": "RUNNING", "task_time_estimate": {"status": "estimating"}},
        "d": {"phase": "DONE"},
        "turn": {"phase": "RUNNING", "active_turn": True, "task_time_estimate": {"status": "learning"}},
        "clock": {"phase": "RUNNING", "run_active": True},
        "queued": {"phase": "RATE", "active_turn": True, "run_active": True},
    }}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps(status))
    bar = {"total_running": 9, "providers": [{"agents": [
        {"model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_activity_at": stamp},
        {"model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_worked_at": stamp},
        {"model": "Other Model", "kind": "codex", "reasoning_effort": "low", "last_activity_at": stamp},
        {"model": "Stale Model", "kind": "codex", "last_activity_at": datetime.fromtimestamp(now - 90_000, timezone.utc).isoformat()},
    ]}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar))
    activity = json.loads((tmp_path / "daily_activity.json").read_text())
    line = module.activity_presence_line(tmp_path, status, bar, activity, now)
    assert line == "4 running | 4 commits | 670M tokens | 2h30m total runtime | GPT-6.2 Sol (high) as favourite model", line
    print(None)


def test_afk_presence_falls_back_to_activity_and_sampled_runtime(monkeypatch, tmp_path):
    """Use the activity document's daily tokens and the sampled harness ledger when the primary files are missing, and prorate stale commits.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import time
    from datetime import date, datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_presence_fallback", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    today = date.today()
    yesterday = today - timedelta(days=1)
    stale = datetime.fromtimestamp(now - 3600, timezone.utc).isoformat()
    activity = {"updated_at": stale, "commits_24h": 99, "daily": {"commits": {today.isoformat(): 3}, "tokens": {today.isoformat(): 5_000, yesterday.isoformat(): 7_000}}}
    (tmp_path / "daily_activity.json").write_text(json.dumps(activity))
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({"daily": {today.isoformat(): {"codex": 1800.0, "vibe": 1800.0}}}))
    line = module.activity_presence_line(tmp_path, {}, {}, activity, now)
    assert line == "0 running | 3 commits | 12K tokens | 1h00m total runtime | Unavailable as favourite model", line
    empty = tmp_path / "empty"
    empty.mkdir()
    assert module.activity_presence_line(empty, {}, {}, {}, now) is None
    print(None)


def test_draw_daily_activity_renders_presence_line_or_commits_heading(monkeypatch):
    """Draw the overlay-format presence line when provided, else the rolling commit heading.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_presence_draw", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    day = date.today().isoformat()
    activity = {"commits_24h": 9, "daily": {"commits": {day: 3}, "tokens": {day: 1000}}}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    monkeypatch.setattr(module, "fit_card_text", lambda _canvas, text, _width, _size, bold=False: text)
    module.draw_daily_activity(canvas, activity, 600, 3000, 1.0, presence="1 running | 9 commits | 1K tokens | 5m total runtime | Model (low) as favourite model")
    calls = canvas.create_text.call_args_list
    presence = next(call for call in calls if call.kwargs.get("tags") == "activity-presence")
    assert presence.kwargs["text"] == "1 running | 9 commits | 1K tokens | 5m total runtime | Model (low) as favourite model"
    assert presence.args[0] == 48 and presence.args[1] == 600
    assert all(call.kwargs.get("text") != "9 COMMITS (24H)" for call in calls)
    canvas.reset_mock()
    module.draw_daily_activity(canvas, activity, 600, 3000, 1.0)
    calls = canvas.create_text.call_args_list
    assert any(call.kwargs.get("text") == "9 COMMITS (24H)" for call in calls), calls
    assert all(call.kwargs.get("tags") != "activity-presence" for call in calls)
    print(None)


def test_afk_daily_activity_shows_red_redstar_beside_star(monkeypatch):
    """Draw unsigned red losses and yellow gains together inside the same day.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_redstar", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    today = date.today()
    day = today.isoformat()
    previous = (today - timedelta(days=1)).isoformat()
    future = (today + timedelta(days=1)).isoformat()
    activity = {"daily": {
        "commits": {day: 37}, "stars": {day: 2},
        "minus_stars": {day: 1, previous: 3, future: 99}, "tokens": {day: 5000},
        "runtime": {day: {"seconds": 63, "label": "1:03", "color": "#78ff67"}},
    }}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(text) * size)
    module.draw_daily_activity(canvas, activity, 600, 800, 1.0)
    calls = canvas.create_text.call_args_list
    texts = [call.kwargs.get("text") for call in calls]
    red = next(call for call in calls if call.kwargs.get("text") == "★1")
    yellow = next(call for call in calls if call.kwargs.get("text") == "★2")
    other = next(call for call in calls if call.kwargs.get("text") == "37  5K")
    losses = [call.kwargs["text"] for call in calls if call.kwargs.get("tags") == "activity-redstar"]
    assert sorted(losses) == ["★1", "★3"]
    assert "-★1" not in texts and "★99" not in texts
    assert red.kwargs.get("fill") == "#ff6b6b" and yellow.kwargs.get("fill") == "#f6cf53"
    timer = next(call for call in calls if call.kwargs.get("tags") == "activity-runtime")
    weekday = (today.weekday() + 1) % 7
    row_top = 652 + weekday * 32
    cell_width = (800 - 2 * 48 - 46) / 12 - 3
    center = 94 + cell_width / 2
    assert red.args[1] == yellow.args[1] == row_top + 14.5
    assert other.args[1] < red.args[1] < timer.args[1]
    assert other.args[0] == timer.args[0] == center
    assert other.kwargs["anchor"] == timer.kwargs["anchor"] == "center"
    assert 94 <= red.args[0] < yellow.args[0] < center
    assert yellow.args[0] + len("★2") * yellow.kwargs["font"][1] <= center - len("37  5K") * other.kwargs["font"][1] / 2

    for gained, lost in ((0, 0), (1, 0), (0, 1)):
        canvas.reset_mock()
        activity["daily"]["stars"] = {day: gained}
        activity["daily"]["minus_stars"] = {day: lost}
        module.draw_daily_activity(canvas, activity, 600, 3000, 1.0)
        calls = canvas.create_text.call_args_list
        left = 94
        painted_width = (3000 - 2 * 48 - 46) / 12 - 3
        for label in ("37  5K", "1:03"):
            metric = next(call for call in calls if call.kwargs.get("text") == label)
            assert metric.args[0] == left + painted_width / 2
            assert metric.kwargs["anchor"] == "center"
        star_calls = [call for call in calls if call.kwargs.get("tags") in ("activity-star", "activity-redstar")]
        assert len(star_calls) == gained + lost
        if star_calls:
            single = star_calls[0]
            drawn_width = len("★1") * single.kwargs["font"][1]
            assert abs(single.args[0] + drawn_width / 2 - (left + painted_width / 4)) < 0.001
            assert single.args[1] == row_top + 14.5
    print(None)

def test_afk_week_headers_show_smaller_centered_day_month_date(monkeypatch):
    """Draw each column's Sunday as day.month without a year, smaller and centered below the weekly header.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    import re
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_week_date", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    today = date.today()
    day = today.isoformat()
    activity = {"daily": {
        "commits": {day: 3}, "stars": {day: 1}, "tokens": {day: 12000},
        "runtime": {day: {"seconds": 63, "label": "1:03", "color": "#78ff67"}},
    }}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(text) * size)
    top, width, scale = 600, 3000, 1.0
    module.draw_daily_activity(canvas, activity, top, width, scale)
    calls = canvas.create_text.call_args_list
    date_calls = [call for call in calls if call.kwargs.get("tags") == "activity-week-date"]
    assert len(date_calls) == 12
    header_y = top + 32 * scale
    start_y = header_y + 20 * scale
    cell_width = (width - 2 * 48 * scale - 46 * scale) / 12
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    header_fonts = {call.args[0]: call.kwargs["font"][1] for call in calls
                    if re.fullmatch(r"W\d{2}  .+", str(call.kwargs.get("text", "")))}
    assert len(header_fonts) == 12
    for week, call in enumerate(date_calls):
        column_sunday = sunday - timedelta(weeks=week)
        expected = f"{column_sunday.day}.{column_sunday.month}"
        text = str(call.kwargs["text"])
        assert text == expected
        assert re.fullmatch(r"\d{1,2}\.\d{1,2}", text), text
        assert not re.search(r"\d{4}", text), text
        x = 48 * scale + 46 * scale + week * cell_width
        assert call.args[0] == x + cell_width / 2
        assert call.kwargs["anchor"] == "center"
        assert header_y < call.args[1] < start_y
        assert call.kwargs["font"][1] < header_fonts[call.args[0]]
    print(None)

def test_afk_heading_shows_playing_spotify_track(monkeypatch, tmp_path):
    """Show the playing Spotify song with a musical note in the heading.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_title", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "Example Song", raising=False)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Example Song" in texts, texts
    song = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Example Song")
    assert song.args[1] == 26
    assert not any("LIVE OVERVIEW" in text for text in texts)
    assert any(call.kwargs.get("anchor") == "ne" and ":" in str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    notes = [call for call in canvas.create_oval.call_args_list if call.kwargs.get("tags") == "spotify-note"]
    assert len(notes) == 2 and all(call.args[2] < song.args[0] for call in notes)
    assert any(call.kwargs.get("tags") == "spotify-note" for call in canvas.create_polygon.call_args_list)
    assert "Agent activity" not in texts
    print(None)


def test_spotify_playback_query_accepts_only_playing_song(monkeypatch):
    """Read a playing Spotify title from MPRIS without treating paused media as playing.

    Parameters: monkeypatch - isolated D-Bus subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("afk_spotify_query", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reply = "({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>}>},)"
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    assert module.query_spotify_playback() == "A Song"
    reply = "({'PlaybackStatus': <'Paused'>, 'Metadata': <{'xesam:title': <'A Song'>}>},)"
    assert module.query_spotify_playback() is None
    print(None)


def test_afk_heading_shows_no_song_when_spotify_is_idle(monkeypatch, tmp_path):
    """Show the plain playback empty state when no Spotify song is playing.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_idle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "No song playing" in texts, texts
    assert not any("LIVE OVERVIEW" in text for text in texts)
    assert not any("♫" in text for text in texts)
    assert not any(call.kwargs.get("tags") == "spotify-note" for call in canvas.create_oval.call_args_list)
    print(None)


def test_afk_shows_reasoning_effort_with_distinct_colors(monkeypatch, tmp_path):
    """Show current effort and retain the launch fallback for older status rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "tmux_name": "one", "kind": "codex"}, {"phase": "RUNNING", "tmux_name": "two", "kind": "codex", "reasoning_effort": "xhigh"}]}))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions": {"1": {"tmux_name": "one", "launch_command": ["codex", "-m", "gpt-6.1-terra", "-c", "model_reasoning_effort=low"]}, "2": {"tmux_name": "two", "launch_env": {"CODEX_AGENT_REASONING_EFFORT": "high"}}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    low = next(call for call in calls if call.kwargs.get("text") == "LOW")
    high = next(call for call in calls if call.kwargs.get("text") == "XHIGH")
    assert low.kwargs["fill"] == "#42e68b"
    assert high.kwargs["fill"] != low.kwargs["fill"]
    assert all(call.kwargs.get("text") != "HIGH" for call in calls)
    assert any("GPT-6.1 Terra" in str(call.kwargs.get("text", "")) for call in calls)
    print(None)


def test_afk_shows_queued_resume_but_not_ordinary_idle(monkeypatch, tmp_path):
    """Show a scheduled auto-continue with its countdown and hide ordinary idle rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_queued_resume", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agent_status_snapshot.json"
    now = datetime.now(timezone.utc)
    clock = MagicMock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr(module, "datetime", clock)
    deadline = (now + timedelta(minutes=4, seconds=12)).isoformat()
    status.write_text(json.dumps({"entries": [{"phase": "WAITING", "title": "Scheduled task", "queued_reset_at": deadline}, {"phase": "DONE", "title": "Idle task"}]}))
    module.watch()
    window.deiconify.assert_called_once()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Scheduled task" in texts and "Idle task" not in texts, texts
    timer = next((call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "-4:12"), None)
    assert timer is not None, texts
    title = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Scheduled task")
    assert timer.args == (title.args[0], title.args[1] + 27)
    assert timer.kwargs["fill"] == "#f5c451"
    assert all("Resumes in" not in text and text != "Estimating time" for text in texts), texts
    canvas.reset_mock()
    window.reset_mock()
    status.write_text(json.dumps({"entries": [{"phase": "DONE", "title": "Idle task"}, {"phase": "WAITING", "queued_reset_at": "bad deadline"}, {"phase": "WAITING", "queued_reset_at": (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()}]}))
    module.watch()
    window.deiconify.assert_not_called()
    print(None)


def test_daily_activity_is_pinned_for_sparse_and_crowded_sessions(monkeypatch):
    """Keep the graph at the same visible bottom edge for any card count.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_pinned_activity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    positions = []
    for count in (1, 20):
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 900
        module.draw_dashboard(canvas, {"entries": [{"phase": "RUNNING", "workspace": i + 1} for i in range(count)]})
        heading = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
        positions.append(heading.args[1])
    assert positions[0] == positions[1]
    assert 600 <= positions[0] < 900
    print(None)


def test_crowded_afk_cards_cycle_behind_pinned_activity(monkeypatch):
    """Cycle crowded cards through the viewport while preserving the fixed footer.

    Parameters: monkeypatch - isolated desktop probes and clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_pinned_cycle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    rows = [{"phase": "RUNNING", "workspace": i + 1, "title": f"Task {i}"} for i in range(40)]
    pages = []
    for tick in (0, 8, 16):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 900
        module.draw_dashboard(canvas, {"entries": rows})
        heading = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
        assert heading.args[1] == 670
        header = next(call for call in canvas.create_rectangle.call_args_list if call.args[:2] == (0, 0) and call.kwargs.get("fill") == "#0a1421")
        header_bottom = header.args[3]
        cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
        assert cards, "expected cards to be drawn"
        for call in cards:
            assert call.args[1] >= header_bottom - 1 and call.args[3] <= 670, call.args
        titles = {str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list if str(call.kwargs.get("text", "")).startswith("Task ")}
        pages.append(titles)
    assert pages[0] and pages[0] != pages[2], pages
    print(None)


def test_afk_overflowing_cards_are_never_sliced_at_viewport_edges(monkeypatch):
    """Draw only whole cards inside the viewport while crowded cards page.

    Parameters: monkeypatch - isolated desktop probes and clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_no_slice", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    rows = [{"phase": "RUNNING", "workspace": i + 1, "title": f"Task {i}"} for i in range(40)]
    pages = []
    for tick in (0, 8, 16, 24):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 900
        module.draw_dashboard(canvas, {"entries": rows})
        footer = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text", "").startswith("STARS GAINED"))
        footer_top = footer.args[1]
        header = next(call for call in canvas.create_rectangle.call_args_list if call.args[:2] == (0, 0) and call.kwargs.get("fill") == "#0a1421")
        header_bottom = header.args[3]
        cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
        assert cards, "expected cards to be drawn"
        for call in cards:
            assert call.args[1] >= header_bottom - 1, (tick, call.args, header_bottom)
            assert call.args[3] <= footer_top, (tick, call.args, footer_top)
        titles = {str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list if str(call.kwargs.get("text", "")).startswith("Task ")}
        pages.append(titles)
    assert pages[0] and len(set(map(frozenset, pages))) > 1, "expected the visible cards to cycle between pages"
    print(None)


def test_afk_daily_and_weekly_token_totals_use_billions(monkeypatch, tmp_path):
    """Show billion-token daily cells and weekly headers while retaining millions.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_billion_tokens", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    activity = tmp_path / "daily_activity.json"
    for amount, expected in ((999000000, "999M"), (1000000000, "1.00B"), (1500000000, "1.50B")):
        canvas.reset_mock()
        activity.write_text(json.dumps({"daily": {"tokens": {date.today().isoformat(): amount}}}))
        module.watch()
        texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
        assert expected in texts, (amount, texts)
        assert any(text.startswith("W") and expected in text for text in texts), (amount, texts)
    print(None)


def test_afk_shows_spotify_artists_and_title_from_mpris(monkeypatch, tmp_path):
    """Display the playing Spotify artists and title with the existing note icon.

    Parameters: monkeypatch - isolated desktop and MPRIS probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_artist", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: module.query_spotify_playback())
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    reply = '''({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'Big Boss Returns'>, 'xesam:artist': <['Metal Gear Solid', 'Guest Artist']>}>},)'''
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Metal Gear Solid, Guest Artist - Big Boss Returns" in texts, texts
    assert len([call for call in canvas.create_oval.call_args_list if call.kwargs.get("tags") == "spotify-note"]) == 2
    print(None)


def test_spotify_artist_metadata_handles_escaping_and_absence(monkeypatch):
    """Preserve quoted artists and fall back to the song when artists are missing.

    Parameters: monkeypatch - isolated MPRIS subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("afk_spotify_artist_edges", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reply = '''({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <["Artist's Name"]>}>},)'''
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply))
    assert module.query_spotify_playback() == "Artist's Name - A Song"
    reply = "({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <[]>}>},)"
    assert module.query_spotify_playback() == "A Song"
    reply = "({'PlaybackStatus': <'Paused'>, 'Metadata': <{'xesam:title': <'A Song'>, 'xesam:artist': <['Artist']>}>},)"
    assert module.query_spotify_playback() is None
    print(None)


def test_spotify_playback_title_throttles_unless_forced(monkeypatch):
    """Query at most once per throttle window in the background; forced calls query synchronously.

    Parameters: monkeypatch - isolated module state and thread spawning.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_spotify_throttle", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    started = []
    queries = []

    class FakeThread:
        """Run the refresh target synchronously when constructed."""
        def __init__(self, target, daemon, name):
            """Record the thread and run its target immediately.
            Parameters: self - fake thread; target - refresh callable; daemon - daemon flag; name - thread name.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} target={target} daemon={daemon} name={name}")
            started.append(name)
            target()
            print(None)
        def start(self):
            """Pretend to start the already-run thread.
            Parameters: self - fake thread.
            Returns: None.
            """
            print(f"self={self}")
            print(None)

    def fake_query():
        """Record the query and return a fixed title.

        Parameters: none.
        Returns: the fixed song title.
        """
        print("parameters=none")
        queries.append("q")
        result = "Song A"
        print(result)
        return result
    monkeypatch.setattr(module.threading, "Thread", FakeThread)
    monkeypatch.setattr(module, "query_spotify_playback", fake_query)
    module._spotify_title = "Old Song"
    module._spotify_checked = module.time.monotonic()
    module._spotify_refreshing = False
    assert module.spotify_playback_title() == "Old Song"
    assert queries == [] and started == []
    assert module.spotify_playback_title(force=True) == "Song A"
    assert queries == ["q"] and started == []
    module._spotify_checked = 0.0
    module._spotify_refreshing = False
    module.spotify_playback_title()
    assert started == ["acc-spotify-status"]
    print(None)


def test_manual_show_first_frame_has_current_song(monkeypatch, tmp_path):
    """Show the current song on the very first frame of a manually opened window.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_manual_first_frame", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    titles = []

    def draw(canvas, snapshot, viewport=None):
        """Record the song shown in each drawn frame.

        Parameters: canvas - drawing surface; snapshot - dashboard document; viewport - target pixel size.
        Returns: None.
        """
        print(f"canvas={canvas} snapshot={snapshot} viewport={viewport}")
        titles.append(snapshot.get("spotify_title"))
        print(None)
    monkeypatch.setattr(module, "draw_dashboard", draw)
    monkeypatch.setattr(module, "query_spotify_playback", lambda: "Artist - Song")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_frames():
        """Draw two more frames after the opening one.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_frames
    module.watch(manual=True)
    assert titles == ["Artist - Song"] * 3, titles
    print(None)


def test_watch_polls_spotify_continuously_and_forces_on_media(monkeypatch, tmp_path):
    """Parse the song on every background tick and immediately when a media key arrives.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_background", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    forces = []

    def record_title(force=False):
        """Record each background poll and its force flag.

        Parameters: force - whether an immediate refresh was requested.
        Returns: None.
        """
        print(f"force={force}")
        forces.append(force)
        print(None)
        return None
    monkeypatch.setattr(module, "spotify_playback_title", record_title)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_ticks():
        """Run three polls after the initial tick, delivering a media key before the middle one.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert forces == [False, False, True, False], forces
    assert window.deiconify.call_count == 0
    print(None)


def test_opening_afk_window_forces_spotify_refresh(monkeypatch, tmp_path):
    """Force one immediate song query on the frame that opens the window.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_spotify_open", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    idle = iter([30000, 30000])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    forces = []

    def record_title(force=False):
        """Record each poll and its force flag.

        Parameters: force - whether an immediate refresh was requested.
        Returns: None.
        """
        print(f"force={force}")
        forces.append(force)
        print(None)
        return None
    monkeypatch.setattr(module, "spotify_playback_title", record_title)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)

    def run_ticks():
        """Run one more poll after the window opened.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert forces == [False, True, False, False], forces
    assert window.deiconify.call_count == 1
    print(None)


def test_afk_context_uses_color_without_goal_or_prompt_prefix(monkeypatch, tmp_path):
    """Display goal and prompt text in their colors without artificial prefixes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_unprefixed_context", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"phase": "RUNNING", "session_context": {"kind": "goal", "text": "Build the feature"}}, {"phase": "RUNNING", "session_context": {"kind": "prompt", "text": "Check the result"}}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    module.watch()
    calls = canvas.create_text.call_args_list
    goal = next(call for call in calls if call.kwargs.get("text") == "Build the feature")
    prompt = next(call for call in calls if call.kwargs.get("text") == "Check the result")
    assert goal.kwargs["fill"] == "#c59af4"
    assert prompt.kwargs["fill"] == "#a9bac8"
    print(None)


def test_afk_header_reclaims_space_below_clock(monkeypatch):
    """Place the usage panel directly below the compact song and clock header.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_compact_header", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    module.draw_dashboard(canvas, {"spotify_title": "Artist - Song", "entries": [
        {"phase": "RUNNING", "workspace": 1, "category": "feature", "category_color": "4ade80"}]})
    panel = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#101f2d")
    separator = next(call for call in canvas.create_line.call_args_list if call.kwargs.get("fill") == "#2b4053")
    badge = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "FEATURE")
    footer = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
    assert separator.args[1] == 80
    assert panel.args[1] == 97
    assert badge.args[1] == 200
    assert badge.kwargs["fill"] == "#4ade80"
    assert footer.args[1] == 670
    print(None)


def test_afk_effort_sits_immediately_after_model_before_branch(monkeypatch):
    """Place the colored effort after measured model text and before the branch.

    Parameters: monkeypatch - isolated font and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort_alignment", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 8))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    snapshot = {"codex_instance_count": 2, "entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": 1, "model": "GPT-6.1 Terra", "reasoning_effort": "high", "branch": "master"}]}
    module.draw_dashboard(canvas, snapshot)
    calls = canvas.create_text.call_args_list
    model = next(call for call in calls if call.kwargs.get("text") == "GPT-6.1 Terra")
    effort = next(call for call in calls if call.kwargs.get("text") == "HIGH")
    branch = next(call for call in calls if "master" in str(call.kwargs.get("text", "")))
    assert effort.kwargs["anchor"] == "nw"
    assert 0 < effort.args[0] - (model.args[0] + len("GPT-6.1 Terra") * 8) <= 12
    assert branch.args[0] > effort.args[0] + len("HIGH") * 8
    assert effort.kwargs["fill"] == "#ffc64f"
    print(None)


def test_afk_effort_remains_visible_with_long_model(monkeypatch):
    """Fit a long model name before the effort without overlapping its details.

    Parameters: monkeypatch - isolated font and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort_long_model", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 8))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 900
    canvas.winfo_height.return_value = 900
    snapshot = {"codex_instance_count": 2, "entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": 1, "model": "A very long model name " * 12, "reasoning_effort": "xhigh"}]}
    module.draw_dashboard(canvas, snapshot)
    calls = canvas.create_text.call_args_list
    model = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("A very long"))
    effort = next(call for call in calls if call.kwargs.get("text") == "XHIGH")
    assert model.kwargs["text"].endswith("…")
    assert effort.args[0] >= model.args[0] + len(model.kwargs["text"]) * 8
    assert effort.args[0] + len("XHIGH") * 8 < 500
    print(None)


def test_afk_smooth_text_renders_antialiased_transparent_png():
    """Render antialiased text into an image accepted by the actual Tk canvas.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    import os
    import tkinter as tk
    import pytest
    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    spec = importlib.util.spec_from_file_location("afk_real_font", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tk.Tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root, width=400, height=80)
        canvas.create_text(0, 0, anchor="nw", text="Smooth dashboard", font=("Sans", 28, "bold"))
        module.enable_smooth_text(canvas)
        canvas.delete("all")
        item = canvas.create_text(0, 0, anchor="nw", text="Smooth dashboard", font=("Sans", 28, "bold"))
        assert canvas.type(item) == "image"
        assert canvas._afk_text_cache
        assert module.measure_card_text(canvas, "WWWW", 28) > module.measure_card_text(canvas, "iiii", 28)
    finally:
        root.destroy()
    print(None)


def test_smooth_dashboard_draws_all_text_with_real_canvas():
    """Render the actual dashboard as retained antialiased image labels.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    import os
    import tkinter as tk
    import pytest
    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    spec = importlib.util.spec_from_file_location("afk_real_dashboard", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tk.Tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root, width=1600, height=900)
        canvas.winfo_width = lambda: 1600
        canvas.winfo_height = lambda: 900
        module.enable_smooth_text(canvas)
        snapshot = {"spotify_title": "Artist - Song", "entries": [{"phase": "RUNNING", "title": "Example", "model": "GPT-6.1 Terra", "reasoning_effort": "high"}]}
        module.draw_dashboard(canvas, snapshot)
        assert any(key[0] == "Artist - Song" for key in canvas._afk_text_cache)
        assert any(key[0] == "HIGH" for key in canvas._afk_text_cache)
        assert not any(canvas.type(item) == "text" for item in canvas.find_all())
        assert len(canvas._afk_frame_images) > 20
        width, height, png = canvas._afk_text_renderer.render("Smooth", 28, True, "#f4f8ff")
        assert width > 0 and height > 0 and png.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10)))
        module.draw_dashboard(canvas, snapshot)
        assert len(canvas._afk_text_cache) <= 512
    finally:
        root.destroy()
    print(None)


def test_afk_context_compacts_numbered_image_paths(monkeypatch, tmp_path):
    """Replace adjacent and separated image-file paths with numbered image markers.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_image_markers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 2400
    canvas.winfo_height.return_value = 1200
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2400x1200+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agent_status_snapshot.json"
    for context, expected in (
        ("image file: /home/mk/.codex/attachments/abc/image-1.pngthe font looks rough", "🖼 1 the font looks rough"),
        ("image file: /tmp/a.png image file: /tmp/b.jpg compare them and image file: /tmp/c.webp later", "🖼 1,2 compare them and 🖼 3 later"),
        ("make it instead what is that 0.0 gb[Image #1] ok just add home directory", "make it instead what is that 0.0 gb🖼 1 ok just add home directory"),
        ("two images [Image #1] and [Image #2] here", "two images 🖼 1 and 🖼 2 here"),
        ("see @/tmp/shot.png and @'/tmp/my shot.png' done", "see 🖼 1 and 🖼 2 done"),
        ("fix the menu <image name=\"🖼 1\" path=\"/tmp/codex-clipboard-Ex3n1.png\"> </image> please", "fix the menu 🖼 1 please"),
        ("<image path=\"/tmp/clip.png\">", "🖼 1"),
        ("two <image name=\"a\" path=\"/tmp/1.png\"> </image> and <image name=\"b\" path=\"/tmp/2.png\">x</image>", "two 🖼 1 and 🖼 2"),
        ("see [Image #2]: /tmp/shot.png now", "see 🖼 2 now"),
        ("plain prompt without images", "plain prompt without images"),
    ):
        canvas.reset_mock()
        status.write_text(json.dumps({"entries": [{"phase": "RUNNING", "session_context": {"kind": "prompt", "text": context}}]}))
        module.watch()
        texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
        assert expected in texts, (context, texts)
        assert all("/tmp/" not in text and "/home/mk/" not in text for text in texts), texts
        assert all("[Image" not in text for text in texts), texts
    print(None)


def test_afk_reset_countdown_ticks_in_real_time(monkeypatch, tmp_path):
    """Update both reset countdowns each second and handle missing or past resets.

    Parameters: monkeypatch - isolated desktop, clock and filesystem probes; tmp_path - temporary state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_reset_countdown", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    now = 1794480000
    clock = [now]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    callbacks = [True]
    def next_tick(delay, callback):
        """Run exactly one subsequent watcher tick.

        Parameters: delay - requested delay; callback - scheduled refresh.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        if callbacks:
            callbacks.pop()
            clock[0] += 1
            callback()
        print(None)
    window.after.side_effect = next_tick
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "windows": [{"label": "5h", "used_percent": 20, "resets_at": now + 3600}, {"label": "week", "used_percent": 40, "resets_at": now + 90061}, {"label": "long", "used_percent": 40, "resets_at": now + 129600}, {"label": "longer", "used_percent": 40, "resets_at": now + 133200}, {"label": "missing", "used_percent": 10}, {"label": "past", "used_percent": 10, "resets_at": now - 5}]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("5h" in text and " · 1h0m · " in text for text in texts), texts
    assert any("5h" in text and " · 59:59 · " in text for text in texts), texts
    assert any("week" in text and " · 25h1m · " in text for text in texts), texts
    assert any("longer" in text and " · 1d13h · " in text for text in texts), texts
    assert any("long" in text and " · 1d12h · " in text for text in texts), texts
    assert any("long" in text and " · 35h59m · " in text for text in texts), texts
    assert any("missing" in text and "reset unavailable" in text for text in texts), texts
    assert any("past" in text and "reset due" in text for text in texts), texts
    print(None)


def test_afk_hides_forecast_when_displayed_remaining_is_zero(monkeypatch, tmp_path):
    """Omit exhausted projections while keeping reset countdown and nonzero forecasts.

    Parameters: monkeypatch - isolated desktop, clock and state; tmp_path - temporary tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_exhausted_projection", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1000
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module.time, "time", lambda: 1794480000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    now = 1794480000
    path.write_text(json.dumps({"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "windows": [{"label": "5h", "used_percent": 100, "resets_at": now + 3600, "exhaustion_at": now + 120, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}, {"label": "week", "used_percent": 99.7, "resets_at": now + 7200, "exhaustion_at": now + 180, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}]}, {"id": 2, "windows": [{"label": "5h", "used_percent": 99, "resets_at": now + 3600, "exhaustion_at": now + 240, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}]}]}}}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert sum("0% left" in text and "reset" in text for text in texts) == 2, texts
    assert any(" · 1h0m · " in text for text in texts), texts
    assert sum("Projected limit" in text for text in texts) == 1, texts
    assert any("1% left" in text for text in texts), texts
    print(None)


def test_activity_token_labels_at_magnitude_boundaries():
    """Render compact token counts in both weekly and daily activity labels.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_token_labels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for count, expected in [(2500000, "2.5M"), (99900000, "99.9M"), (100000000, "100M"), (999000000, "999M"), (1650000000, "1.65B"), (10000000000, "10.00B")]:
        canvas = MagicMock()
        module.draw_daily_activity(canvas, {"daily": {"tokens": {date.today().isoformat(): count}}}, 0, 1920, 1)
        texts = [call.kwargs.get("text", "") for call in canvas.create_text.call_args_list]
        assert expected in texts, (count, texts)
        assert any(text.startswith("W") and text.endswith("  " + expected) for text in texts), (count, texts)
    print(None)


def test_media_activity_does_not_hide_visible_indicator(monkeypatch, tmp_path):
    """Keep the display visible across media input and hide it for normal input.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_regression", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    idle = [30000]
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def run_ticks():
        """Deliver media then ordinary activity between watcher polls.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        for message, expected in ((b"media", 1), (b"activity", 2)):
            idle[0] = 0
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.sendto(message, "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
            callbacks.pop(0)()
            assert window.withdraw.call_count == expected, message
        print(None)
    window.mainloop.side_effect = run_ticks
    module.watch()
    assert window.deiconify.call_count == 1
    print(None)


def test_media_arriving_during_idle_query_keeps_window_visible(monkeypatch, tmp_path):
    """Keep the indicator visible when media arrives during the GNOME query.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_race", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    calls = []
    def idle_query():
        """Deliver media while the second desktop idle query is in progress.

        Parameters: none.
        Returns: desktop idle milliseconds.
        """
        print("parameters=none")
        calls.append(None)
        if len(calls) == 2:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        result = 30000 if len(calls) == 1 else 0
        print(result)
        return result
    monkeypatch.setattr(module, "idle_milliseconds", idle_query)
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    window.mainloop.side_effect = lambda: callbacks.pop(0)()
    module.watch()
    assert window.withdraw.call_count == 1
    print(None)


def test_delayed_media_notification_does_not_flash_display(monkeypatch, tmp_path):
    """Keep the display visible if the media report follows the idle reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_delayed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    values = iter([30000, 0, 250])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(values))
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Deliver media just after the watcher sees the idle reset.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_mouse_wakes_after_media_that_did_not_reset_desktop(monkeypatch, tmp_path):
    """Do not mistake later ordinary desktop activity for a media reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_then_mouse", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = [100.0]
    idle = [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Send media without an idle reset, then simulate mouse activity.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        now[0] += 1.0
        idle[0] = 0
        callbacks.pop(0)()
        if window.withdraw.call_count == 1:
            now[0] += 0.35
            idle[0] = 350
            callbacks.pop(0)()
        assert window.withdraw.call_count == 2
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_media_timestamp_matches_idle_reset_after_poll_delay(monkeypatch, tmp_path):
    """Preserve the display when a media event precedes the next poll.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import socket
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_media_timestamp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [99.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Send a timestamped media event one second before the next poll.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"media:100.0", "\0acc-afk-" + __import__("hashlib").sha256(os.fsencode(tmp_path)).hexdigest())
        now[0], idle[0] = 101.0, 1000
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        if callbacks:
            now[0], idle[0] = 101.35, 1350
            callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_standalone_desktop_media_does_not_dismiss(monkeypatch, tmp_path):
    """Keep the indicator visible using its own desktop media observer.

    Parameters: monkeypatch - isolated desktop and observer; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_standalone_media", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, monitor = MagicMock(), MagicMock()
    monitor.drain.side_effect = [set(), {b"media:100.0"}]
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: monitor)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [99.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Run the next poll after a desktop media event.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        now[0], idle[0] = 101.0, 1000
        callbacks.pop(0)()
        assert window.withdraw.call_count == 1
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    monitor.close.assert_called_once()
    print(None)


def test_desktop_media_monitor_uses_raw_event_time(monkeypatch):
    """Preserve the raw event time when the watcher drains it later.

    Parameters: monkeypatch - isolated clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_time", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read_fd, write_fd = os.pipe()
    process = MagicMock()
    process.stdout.fileno.return_value = read_fd
    monkeypatch.setattr(module.time, "monotonic", lambda: 100.0)
    monitor = module.DesktopMediaMonitor(process, {172})
    try:
        os.write(write_fd, b"EVENT type 13 (RawKeyPress)\n    time: 99000\n    detail: 172\n")
        assert monitor.drain() == {b"media:99.000000"}
    finally:
        os.close(read_fd)
        os.close(write_fd)
    print(None)


def test_desktop_observer_selects_master_keyboard(monkeypatch):
    """Start XInput with a device so it actually subscribes to events.

    Parameters: monkeypatch - isolated X11 commands.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_command", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    popen = MagicMock(return_value=process)
    monitor = MagicMock()
    monkeypatch.setattr(module.subprocess, "check_output", lambda *args, **kwargs: "keycode 172 = XF86AudioPlay")
    monkeypatch.setattr(module.subprocess, "Popen", popen)
    monkeypatch.setattr(module, "DesktopMediaMonitor", lambda *args: monitor)
    assert module.start_desktop_media_monitor() is monitor
    assert popen.call_args.args[0] == ["stdbuf", "-oL", "xinput", "test-xi2", "--root", "Virtual core keyboard"]
    print(None)


def test_installer_reports_missing_x11_media_tools_without_sudo(tmp_path):
    """Report the X11 media dependencies during a simulated user install.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = SCRIPT.parent.parent
    command = r'''source "$1/lib/acc_hotkeys.sh"
# Never touch the real GNOME keybinding store from a test: stub the slot
# registration after sourcing the pure path helpers.
acc_hotkey_register() { printf 'REGISTER:%s\n' "$3"; }
acc_hotkey_unregister() { :; }
source "$1/lib/afk_indicator.sh"
TARGET_HOME="$2"; SCRIPT_DIR="$1"
run_as_target() { "$@"; }
systemctl() { :; }
msg() { :; }
id() { if [ "$1" = "-u" ]; then printf '1000\n'; else command id "$@"; fi; }
command() { if [ "$1" = "-v" ] && { [ "$2" = xinput ] || [ "$2" = xmodmap ]; }; then return 1; fi; builtin command "$@"; }
note_sudo_required() { printf 'REQUIRED:%s\n' "$1"; }
configure_afk_indicator
'''
    result = subprocess.run(["bash", "-c", command, "test", str(root), str(tmp_path)], env={**os.environ, "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin"}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "REQUIRED:apt install xinput x11-xserver-utils" in result.stdout
    assert (tmp_path / ".local/bin/acc-afk-indicator").is_file()
    print(None)


def test_desktop_media_drain_is_bounded_under_continuous_input(monkeypatch):
    """Return to the GUI promptly even if the raw input stream stays busy.

    Parameters: monkeypatch - isolated input stream.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_busy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    process.stdout.fileno.return_value = 123
    monkeypatch.setattr(module.os, "set_blocking", lambda *args: None)
    calls = []
    def read_chunk(fd, count):
        """Simulate a stream that stays readable across many reads.

        Parameters: fd - stream descriptor; count - maximum bytes.
        Returns: a raw-event fragment.
        """
        print(f"fd={fd} count={count}")
        calls.append(None)
        if len(calls) > 10:
            raise BlockingIOError()
        result = b"EVENT type 17 (RawMotion)\n"
        print(result)
        return result
    monkeypatch.setattr(module.os, "read", read_chunk)
    monitor = module.DesktopMediaMonitor(process, {172})
    assert monitor.drain() == set()
    assert len(calls) <= 4
    print(None)


def test_desktop_media_monitor_limits_incomplete_line(monkeypatch):
    """Bound memory if the XInput stream never terminates a line.

    Parameters: monkeypatch - isolated input stream.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_xinput_unterminated", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    process = MagicMock()
    process.stdout.fileno.return_value = 123
    monkeypatch.setattr(module.os, "set_blocking", lambda *args: None)
    chunks = iter([b"x" * 65536, b"x" * 65536, b"x" * 65536, b"x" * 65536])
    monkeypatch.setattr(module.os, "read", lambda *args: next(chunks))
    monitor = module.DesktopMediaMonitor(process, {172})
    assert monitor.drain() == set()
    assert len(monitor.buffer) <= 65536
    print(None)


def test_stale_delayed_media_does_not_mask_mouse_wake(monkeypatch, tmp_path):
    """Reject an old media report when resolving a newer idle reset.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_stale_delayed_media", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, monitor = MagicMock(), MagicMock()
    monitor.drain.side_effect = [set(), set(), {b"media:99.0"}]
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: monitor)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock()))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: "")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now, idle = [100.0], [30000]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle[0])
    callbacks = []
    window.after.side_effect = lambda delay, callback: callbacks.append(callback)
    def simulate():
        """Resolve an idle reset with an older, unrelated media event.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        now[0], idle[0] = 101.0, 0
        callbacks.pop(0)()
        now[0], idle[0] = 101.35, 350
        callbacks.pop(0)()
        assert window.withdraw.call_count == 2
        print(None)
    window.mainloop.side_effect = simulate
    module.watch()
    print(None)


def test_afk_cards_use_available_vertical_space(monkeypatch):
    """Wrap five agents into wider cards when the viewport has room.

    Parameters: monkeypatch - isolated icon and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock())
    monkeypatch.setitem(sys.modules, "tkinter.font", MagicMock())
    spec = importlib.util.spec_from_file_location("afk_card_layout", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "TclError", RuntimeError)
    for height, expected_rows in ((1200, 3), (900, 1)):
        canvas = MagicMock()
        canvas.winfo_width.return_value = 2048
        canvas.winfo_height.return_value = height
        entries = [{"phase": "RUNNING", "workspace": 5, "title": f"Agent {i}"} for i in range(5)]
        module.draw_dashboard(canvas, {"entries": entries})
        cards = [call.args for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
        assert len(cards) == 5
        assert len({card[1] for card in cards}) == expected_rows, (height, cards)
        footer = next(call.args[1] for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
        assert max(card[3] for card in cards) <= footer, (height, cards, footer)
    print(None)


def test_afk_dashboard_shows_vibe_monthly_line_like_codex(monkeypatch):
    """Render the Vibe monthly window in the same style as the Codex limit lines.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_vibe_usage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = 1796083200
    reset_label = datetime.fromtimestamp(reset).astimezone().strftime("%a %d %b %H:%M")
    countdown = "12d13h"
    known = {"available": True, "windows": [{"label": "month", "used_percent": 17.5, "resets_at": reset}]}
    summary = f"month 82% left · {countdown} · reset {reset_label}"
    for vibe, expected in (
        (known, {"Mistral Vibe", summary}),
        ({**known, "windows": [{"label": "month", "used_percent": 100, "resets_at": reset}]},
         {"Mistral Vibe", f"month 0% left · {countdown} · reset {reset_label}"}),
        ({**known, "windows": [{"label": "month", "used_percent": 42}]},
         {"Mistral Vibe", "month 58% left · reset unavailable"}),
        ({**known, "stale": True}, set()),
        ({"available": False, "windows": []}, set()),
    ):
        canvas.reset_mock()
        module.draw_dashboard(canvas, {"codex_status": {"clis": {"vibe": vibe}}})
        texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
        assert expected <= texts, (vibe, texts)
        assert ("Mistral Vibe" in texts) == bool(expected), (vibe, texts)
    print(None)


@pytest.mark.parametrize("overrides, visible, status_message", [
    ({"enabled": True}, True, None),
    ({"stale": True}, False, None),
    ({"available": False}, False, None),
    ({"error": "quota request failed"}, False, None),
    ({"windows": [None, {"used_percent": "invalid"}]}, False, None),
    ({"windows": {"label": "5h"}}, False, None),
    ({"enabled": False}, False, None),
    ({"enabled": True, "stale": True}, True, "Waiting for quota refresh"),
    ({"enabled": True, "available": False, "windows": []}, True, "Waiting for quota refresh"),
    ({"enabled": True, "error": "Antigravity quota unavailable"}, True, "Quota unavailable · retrying"),
])
def test_afk_dashboard_shows_antigravity_quota_windows(monkeypatch, overrides, visible, status_message):
    """Render Antigravity's quotas or startup status while keeping its active card independent.

    Parameters: monkeypatch - isolated fonts and clock; overrides - status fields for this case; visible - whether the quota row should be present; status_message - expected replacement for unavailable numbers.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} overrides={overrides} visible={visible} status_message={status_message}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_antigravity_usage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    hourly_reset = now + 3600
    weekly_reset = now + 4 * 86400
    hourly_label = datetime.fromtimestamp(hourly_reset).astimezone().strftime("%H:%M")
    weekly_label = datetime.fromtimestamp(weekly_reset).astimezone().strftime("%a %H:%M")
    antigravity = {
        "available": True,
        "windows": [
            {"label": "5h", "used_percent": 20, "resets_at": hourly_reset},
            {"label": "week", "used_percent": 40, "resets_at": weekly_reset},
            {"label": "Claude/GPT 5h", "used_percent": 100, "resets_at": hourly_reset},
            {"label": "Claude/GPT week", "used_percent": 50},
            None,
        ],
        **overrides,
    }
    module.draw_dashboard(canvas, {
        "entries": [{"kind": "antigravity", "phase": "RUNNING", "workspace": 1, "title": "Antigravity session"}],
        "codex_status": {"clis": {"antigravity": antigravity}},
    }, (1920, 1080))
    positions = {call.kwargs["text"]: call.args[:2] for call in canvas.create_text.call_args_list}
    assert "Antigravity session" in positions
    assert ("Antigravity" in positions) is visible, positions
    if visible:
        assert "AGENT USAGE  /  CODEX OBSERVED RATE" in positions
    if status_message:
        assert status_message in positions, positions
        assert not any("% left" in label for label in positions)
    elif visible:
        gemini_short = f"Gemini 5h 80% left · 1h0m · reset {hourly_label}"
        gemini_week = f"Gemini week 60% left · 4d0h · reset {weekly_label}"
        claude_short = f"Claude/GPT 5h 0% left · 1h0m · reset {hourly_label}"
        claude_week = "Claude/GPT week 50% left · reset unavailable"
        assert {gemini_short, gemini_week, claude_short, claude_week} <= positions.keys(), positions
        assert positions[gemini_short][0] == positions[claude_short][0]
        assert positions[gemini_week][0] == positions[claude_week][0]
        assert positions[gemini_short][1] == positions[gemini_week][1] < positions[claude_short][1]
        assert positions[claude_short][1] == positions[claude_week][1] < positions["Antigravity session"][1]
    print(None)


def test_afk_dashboard_vibe_line_shows_rate_estimation(monkeypatch):
    """Show the projected monthly limit and observed rate on the Vibe AFK line.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_vibe_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = 1796083200
    projected = {"label": "month", "used_percent": 50, "resets_at": reset,
                 "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    when = datetime.fromtimestamp(now + 3600).astimezone().strftime("%a %H:%M")
    canvas.reset_mock()
    module.draw_dashboard(canvas, {"codex_status": {"clis": {"vibe": {"available": True, "windows": [projected]}}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Mistral Vibe" in texts and any(text.startswith("month 50% left") for text in texts), texts
    assert any(text.startswith("Projected limit") and when in text and " · 12d12h before reset" in text for text in texts), texts

    canvas.reset_mock()
    running = {"entries": [{"kind": "vibe", "phase": "RUNNING", "workspace": 1, "title": "Vibe session"}]}
    plain = {"available": True, "windows": [{"label": "month", "used_percent": 50, "resets_at": reset}]}
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"vibe": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Observed rate · estimating" in texts, texts
    assert not any(text.startswith("Projected limit") for text in texts), texts

    canvas.reset_mock()
    module.draw_dashboard(canvas, {"codex_status": {"clis": {"vibe": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Mistral Vibe" in texts and "Observed rate · estimating" not in texts, texts
    print(None)


def test_afk_antigravity_row_shows_estimated_rate_time_on_same_row(monkeypatch):
    """Show the projected limit and observed rate for Antigravity windows on the provider row.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_antigravity_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = now + 10800
    projected = {"label": "5h", "used_percent": 40, "resets_at": reset,
                 "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    exhausted = {"label": "Claude/GPT 5h", "used_percent": 100, "resets_at": reset}
    running = {"entries": [{"kind": "antigravity", "phase": "RUNNING", "workspace": 1, "title": "Antigravity session"}]}
    when = datetime.fromtimestamp(now + 3600).astimezone().strftime("%a %H:%M")

    canvas.reset_mock()
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"antigravity": {"available": True, "windows": [projected, exhausted]}}}})
    calls = canvas.create_text.call_args_list
    row_label = next(call for call in calls if call.kwargs.get("text") == "Antigravity")
    summary = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Gemini 5h "))
    projections = [call for call in calls if str(call.kwargs.get("text", "")).startswith("Projected limit")]
    assert len(projections) == 1, [call.kwargs.get("text") for call in calls]
    rate = projections[0]
    assert when in rate.kwargs["text"] and "1h0m" in rate.kwargs["text"] and "before reset" in rate.kwargs["text"], rate
    assert rate.args[1] == row_label.args[1] == summary.args[1], (rate.args, row_label.args, summary.args)
    assert rate.args[0] > summary.args[0], (rate.args, summary.args)

    canvas.reset_mock()
    plain = {"available": True, "windows": [{"label": "5h", "used_percent": 40, "resets_at": reset}]}
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"antigravity": plain}}})
    calls = canvas.create_text.call_args_list
    row_label = next(call for call in calls if call.kwargs.get("text") == "Antigravity")
    rates = [call for call in calls if str(call.kwargs.get("text", "")).startswith("Observed rate")]
    assert len(rates) == 1 and rates[0].kwargs["text"] == "Observed rate · estimating", rates
    assert rates[0].args[1] == row_label.args[1], (rates[0].args, row_label.args)
    assert not any(str(call.kwargs.get("text", "")).startswith("Projected limit") for call in calls), calls

    canvas.reset_mock()
    module.draw_dashboard(canvas, {"codex_status": {"clis": {"antigravity": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Antigravity" in texts and "Observed rate · estimating" not in texts and not any(str(text).startswith("Projected limit") for text in texts), texts
    print(None)


def test_workspace_sorted_cards_share_rows(monkeypatch):
    """Lay out workspace-sorted agent cards without breaking at workspace boundaries.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_workspace_rows", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    entries = [
        {"title": title, "phase": "RUNNING", "workspace": workspace}
        for title, workspace in [
            ("Five", 5), ("First four", 4), ("Unknown", None), ("Second four", 4), ("Nine", 9),
        ]
    ]
    module.draw_dashboard(canvas, {"entries": entries})

    titles = {entry["title"] for entry in entries}
    cards = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in titles]
    assert [card.kwargs["text"] for card in cards] == ["First four", "Second four", "Five", "Nine", "Unknown"]
    assert cards[0].args[1] == cards[1].args[1] == cards[2].args[1]
    assert cards[0].args[0] < cards[1].args[0] < cards[2].args[0]
    assert cards[2].args[1] < cards[3].args[1] == cards[4].args[1]
    assert cards[3].args[0] == cards[0].args[0] < cards[4].args[0]
    print(None)


def test_waiting_cards_start_a_spaced_group_below_active_cards(monkeypatch):
    """Place waiting cards in their own row beneath the active sessions.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_waiting_group", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    deadline = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    entries = [
        {"title": "Wait two", "workspace": 2, "phase": "WAITING", "queued_reset_at": deadline},
        {"title": "Active six", "workspace": 6, "phase": "RUNNING"},
        {"title": "Wait one", "workspace": 1, "phase": "WAITING", "queued_reset_at": deadline},
        {"title": "Active five", "workspace": 5, "phase": "RUNNING"},
        {"title": "Active four", "workspace": 4, "phase": "RUNNING"},
        {"title": "Active three", "workspace": 3, "phase": "RUNNING"},
    ]
    module.draw_dashboard(canvas, {"entries": entries})

    titles = {entry["title"] for entry in entries}
    cards = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in titles]
    assert [card.kwargs["text"] for card in cards] == [
        "Active three", "Active four", "Active five", "Active six", "Wait one", "Wait two",
    ]
    active_y = cards[0].args[1]
    waiting_y = cards[4].args[1]
    assert all(card.args[1] == active_y for card in cards[:4])
    assert cards[5].args[1] == waiting_y
    assert waiting_y - active_y > 155 + 20  # Card height and normal row gap at scale 1.
    assert cards[4].args[0] == cards[0].args[0]
    assert cards[5].args[0] == cards[1].args[0]
    canvas.move.assert_not_called()
    print(None)


def test_question_cards_pulse_above_running_and_scheduled_sessions(monkeypatch):
    """Show question cards in a spaced top group with a changing highlight.

    Parameters: monkeypatch - isolated clocks and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_questions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    deadline = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    question = {"title": "Needs an answer", "workspace": 5, "kind": "vibe",
                "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    entries = [
        {"title": "Running", "workspace": 1, "phase": "RUNNING"},
        {"title": "Scheduled", "workspace": 2, "phase": "RATE", "queued_reset_at": deadline},
        question,
        {"title": "Other attention", "workspace": 3, "phase": "ATTN", "phase_reason": "attention-pulse"},
    ]
    highlights = []
    for tick in (0, 1):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 1100
        module.draw_dashboard(canvas, {"entries": entries})
        captions = {call.kwargs.get("text"): call for call in canvas.create_text.call_args_list}
        assert "Other attention" not in captions
        question_y = captions["Needs an answer"].args[1]
        assert captions["AWAITING ANSWERS"].args[1] < question_y
        assert captions["RUNNING AGENTS"].args[1] > question_y + 155
        assert captions["Running"].args[1] > question_y + 175
        assert captions["Scheduled"].args[1] > captions["Running"].args[1]
        highlights.append(next(
            call.kwargs["fill"] for call in canvas.create_rectangle.call_args_list
            if call.args[1] == question_y - 12 and call.args[3] == question_y - 6
        ))
    assert highlights[0] != highlights[1]
    print(None)


@pytest.mark.parametrize(("notice", "capacity"), [
    ("└ Selected model is at capacity. Please try a different model.", True),
    ("└ Selected model is at capacity. Please try a different model.\n"
     "• Working… (10s • esc to interrupt)", False),
    ("■ API Error: 503 service unavailable", False),
])
def test_afk_shows_current_model_capacity_banner(monkeypatch, notice, capacity):
    """Render a capacity warning for the current model block from the tracker.

    Parameters: monkeypatch - isolated desktop probes; notice - visible pane output;
        capacity - whether the dashboard should show a capacity warning.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} notice={notice} capacity={capacity}")
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    from agent_status_publisher import build_agent_status_entries, build_status_snapshot

    module = _load_afk_module("afk_model_capacity")
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    now = datetime.now(timezone.utc)
    name = "acc-codex-capacity"
    pane = (
        f"• Reconnecting... 2/5 (47m 17s • esc to interrupt)\n  {notice}\n\n"
        "  ⚠ 5h limit: 24% left · resets at 7:06 PM · /status\n\n"
        "› Ask Codex to do anything\n\n"
        "  GPT-6.2-Sol high · Context 77% left · 128K used\n"
        "  ← for agents · ? for shortcuts     Pursuing goal (47m) · ⚠ 5 warnings · f2 to view\n"
    )
    entries = build_agent_status_entries(
        {"agents": {}},
        [{"id": "test-session", "kind": "codex", "tmux_name": name}],
        now=now,
        capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True,
        tmux_session_starts=dict,
        activity_state={},
    )
    snapshot = build_status_snapshot(entries, now=now)
    regions = module.draw_dashboard(canvas, snapshot, (1600, 900))
    warnings = [
        call for call in canvas.create_text.call_args_list
        if call.kwargs.get("text") == "! Model at capacity"
    ]
    if capacity:
        assert [row["tmux_name"] for *_, row in regions] == [name]
        assert len(warnings) == 1
        assert warnings[0].kwargs["fill"] == "#ff7185"
    else:
        assert not warnings
    print(None)


def test_afk_watcher_stays_visible_for_an_unanswered_question(monkeypatch, tmp_path):
    """Keep the idle dashboard up when the question is the only live activity.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_question_only", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, canvas, draw = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 600000)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", draw)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    row = {"kind": "vibe", "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    path = tmp_path / "agent_status_snapshot.json"
    path.write_text(json.dumps({"entries": [row]}))
    module.watch()
    window.deiconify.assert_called_once()
    assert draw.call_args.args[1]["entries"][0]["phase_reason"] == "awaiting-user-answer"
    print(None)


def test_card_at_and_focus_agent_argv():
    """Map click points onto card rows and build the taskbar-style focus command.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("acc_afk_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    row = {"note_id": "note-1", "tmux_name": "acc-one"}
    regions = [(10, 20, 110, 120, row)]
    assert module.card_at(regions, 60, 70) is row
    assert module.card_at(regions, 10, 20) is row
    assert module.card_at(regions, 111, 70) is None
    assert module.card_at([], 60, 70) is None
    argv = module.focus_agent_argv(row)
    assert argv[1:] == ["--note-id", "note-1"] and "acc-window-select" in argv[0], argv
    assert module.focus_agent_argv({"tmux_name": "acc-one"}) is None
    assert module.focus_agent_argv("not-a-row") is None
    print(None)


def test_draw_dashboard_returns_clickable_card_regions(monkeypatch):
    """Publish a hit box per drawn agent card for click handling.

    Parameters: monkeypatch - isolated test patches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("acc_afk_regions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "tk", MagicMock())
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    snapshot = {"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "note_id": "n1", "project_path": "/work/alpha"},
    ]}
    regions = module.draw_dashboard(canvas, snapshot)
    assert len(regions) == 1, regions
    x0, y0, x1, y1, row = regions[0]
    assert row["note_id"] == "n1" and x1 > x0 and y1 > y0
    assert canvas._afk_card_regions == regions
    assert module.card_at(regions, (x0 + x1) // 2, (y0 + y1) // 2)["note_id"] == "n1"
    assert module.card_at(regions, x1 + 10, y0) is None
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


def test_manual_show_opens_without_idle_until_clicked_away(monkeypatch, tmp_path):
    """Open the status window immediately in manual mode and close it on focus loss.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_show")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch(manual=True)
    assert "show" in window.events, window.events
    assert ("-alpha", 0.95) in window.events, window.events
    assert window.focused and "focus_force" in window.events
    assert "<FocusOut>" in window.handlers and "<Button-1>" in canvas.handlers
    assert not window.destroyed
    window.handlers["<FocusOut>"](SimpleNamespace())
    assert window.destroyed and "destroy" in window.events
    print(None)


@pytest.mark.parametrize("have_primary", [True, False])
def test_manual_show_maps_a_readable_first_frame(monkeypatch, tmp_path, have_primary):
    """Render a correctly sized first frame without waiting on idle-monitor setup.

    Parameters: monkeypatch - isolated desktop patches; tmp_path - isolated tracker state; have_primary - whether X11 reports a primary monitor.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} have_primary={have_primary}")
    import tkinter as tk

    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    module = _load_afk_module("acc_afk_first_frame")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--show"])
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "title": "Readable agent"},
    ]}))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1600x900+0+0" if have_primary else None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    desktop_calls = []
    monkeypatch.setattr(module, "activity_socket", lambda: desktop_calls.append("activity"))
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: desktop_calls.append("media"))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: desktop_calls.append("idle"))
    monkeypatch.setattr(module, "read_afk_timeout", lambda path: desktop_calls.append("timeout"))
    first_frames = []
    deiconify = tk.Tk.deiconify

    def record_first_frame(window):
        """Record the drawn header and a card at the first map request.

        Parameters: window - real Tk root about to be mapped.
        Returns: None.
        """
        print(f"window={window}")
        canvas, = window.winfo_children()
        width = 1600 if have_primary else window.winfo_screenwidth()
        height = 900 if have_primary else window.winfo_screenheight()
        expected_size = (round(width * 0.9), round(height * 0.9))
        accent = next(
            item for item in canvas.find_all()
            if canvas.type(item) == "rectangle" and canvas.itemcget(item, "fill") == "#5ee5af"
            and canvas.coords(item)[:2] == [0, 0]
        )
        top_line = canvas.coords(accent)
        title_sizes = [size for text, size, _, _ in canvas._afk_text_cache if text == "Readable agent"]
        deiconify(window)
        window.update_idletasks()
        actual_size = (canvas.winfo_width(), canvas.winfo_height())
        first_frames.append((top_line, title_sizes, actual_size, expected_size))
        print(None)

    monkeypatch.setattr(tk.Tk, "deiconify", record_first_frame)
    monkeypatch.setattr(tk.Tk, "mainloop", lambda window: window.destroy())
    module.main()
    (top_line, title_sizes, actual_size, expected_size), = first_frames
    assert top_line == [0, 0, expected_size[0], 7]
    assert title_sizes and min(title_sizes) >= 16
    assert actual_size == expected_size
    assert desktop_calls == []
    print(None)


def test_manual_card_click_focuses_agent_like_taskbar(monkeypatch, tmp_path):
    """Clicking an agent card focuses its window and closes the manual window.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_click")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    row = {"note_id": "note-42", "tmux_name": "acc-one", "phase": "RUNNING"}
    regions = [(0, 200, 400, 355, row)]
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda c, *_: setattr(c, "_afk_card_regions", regions) or regions)
    spawned = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [row]}))
    module.watch(manual=True)
    handler = canvas.handlers["<Button-1>"]
    handler(SimpleNamespace(x=1500, y=800))
    assert spawned == [] and not window.destroyed
    handler(SimpleNamespace(x=200, y=250))
    assert len(spawned) == 1 and spawned[0][1:] == ["--note-id", "note-42"], spawned
    assert "acc-window-select" in spawned[0][0]
    assert window.destroyed
    print(None)


def test_watch_mode_still_hides_on_activity_and_keeps_cards_clickable(monkeypatch, tmp_path):
    """Idle watch mode keeps its hide-on-activity behavior with click bindings present.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_watch_click")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    row = {"note_id": "note-7", "tmux_name": "acc-one", "phase": "RUNNING"}
    regions = [(0, 200, 400, 355, row)]
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    idle = iter([400000, 400000, 500])
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda c, *_: setattr(c, "_afk_card_regions", regions) or regions)
    spawned = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [row]}))
    module.watch()
    assert "show" in window.events and "hide" in window.events, window.events
    assert ("-alpha", 0.8) in window.events, window.events
    assert "<FocusOut>" not in window.handlers
    assert "<Button-1>" in canvas.handlers
    assert not window.focused
    canvas.handlers["<Button-1>"](SimpleNamespace(x=200, y=250))
    assert len(spawned) == 1 and spawned[0][1:] == ["--note-id", "note-7"], spawned
    assert not window.destroyed
    print(None)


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


def test_manual_show_uses_a_slightly_different_background(monkeypatch, tmp_path):
    """Open the dashboard manually (Super+F / --show) with a slightly shifted background color.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_manual_bg")
    assert module.DASHBOARD_BG_MANUAL != module.DASHBOARD_BG

    def channels(color):
        """Split a #rrggbb color into its channels.

        Parameters: color - hex color string.
        Returns: (r, g, b) integer tuple.
        """
        print(f"color={color}")
        result = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
        print(result)
        return result

    base_r, base_g, base_b = channels(module.DASHBOARD_BG)
    manual_r, manual_g, manual_b = channels(module.DASHBOARD_BG_MANUAL)
    assert base_b > base_g, "automatic base stays blue-dominant"
    assert manual_g > manual_b, "manual open reads green-ish"
    assert manual_g - base_g > manual_b - base_b, "the green channel shifts the most"
    window = _ManualWindow()
    canvas, created, make_canvas = _bg_canvas_spy()
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=make_canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch(manual=True)
    assert created["kwargs"].get("bg") == module.DASHBOARD_BG_MANUAL, created
    assert canvas._afk_bg == module.DASHBOARD_BG_MANUAL
    assert {"bg": module.DASHBOARD_BG_MANUAL} in canvas.configured
    print(None)


def test_automatic_idle_show_keeps_the_base_background(monkeypatch, tmp_path):
    """Keep the base background when the dashboard appears automatically after the idle delay.

    Parameters: monkeypatch - isolated test patches; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    module = _load_afk_module("acc_afk_auto_bg")
    window = _ManualWindow()
    canvas, created, make_canvas = _bg_canvas_spy()
    idle = iter([11000, 500, 500])
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=make_canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: next(idle))
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 300}))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
    ]}))
    module.watch()
    assert "show" in window.events, window.events
    assert created["kwargs"].get("bg") == module.DASHBOARD_BG, created
    assert canvas._afk_bg == module.DASHBOARD_BG
    assert {"bg": module.DASHBOARD_BG} in canvas.configured
    assert {"bg": module.DASHBOARD_BG_MANUAL} not in canvas.configured
    print(None)


def test_draw_dashboard_paints_the_manual_background_when_requested(monkeypatch):
    """Use the canvas's manual background for the header, pinned section and footer rects.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_manual_paint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    rows = [{"phase": "RUNNING", "workspace": 1, "title": "Task one"}]
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    canvas.__dict__["_afk_bg"] = module.DASHBOARD_BG_MANUAL
    module.draw_dashboard(canvas, {"entries": rows})
    fills = [call.kwargs.get("fill") for call in canvas.create_rectangle.call_args_list]
    assert module.DASHBOARD_BG_MANUAL in fills, fills
    assert module.DASHBOARD_BG not in fills, fills
    print(None)


@pytest.mark.parametrize(
    "configured_delay,expected_delay",
    [(None, 10), ("15", 15), ("bad", 10), ("0", 10), ("-2", 10)],
)
def test_afk_screensaver_delay_is_independent_of_standby(monkeypatch, tmp_path, configured_delay, expected_delay):
    """Open and dismiss the status dashboard independently of monitor power.

    Parameters: monkeypatch - simulated graphical session; tmp_path - isolated tracker state;
        configured_delay - optional environment value; expected_delay - dashboard threshold in seconds.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} configured_delay={configured_delay} expected_delay={expected_delay}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_screensaver_delay")
    window = _ManualWindow()
    ticks, power = [], []
    idle = 0
    boundary = expected_delay * 1000
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    if configured_delay is None:
        monkeypatch.delenv("ACC_AFK_SCREENSAVER_SECONDS", raising=False)
    else:
        monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", configured_delay)
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "default_audio_sink_muted", lambda: False)
    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module, "set_x11_display_power", lambda awake: power.append((idle, awake)) or True)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({
        "afk_timeout_seconds": 10800,
        "afk_muted_timeout_seconds": 300,
    }))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({
        "entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}],
    }))

    def run_ticks():
        """Check the dashboard and power state after each sampled idle period.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle
        for idle, visible, power_count in (
            (boundary - 1, False, 0), (boundary, True, 0), (0, False, 0),
            (boundary, True, 0), (10_800_000, False, 1), (200, False, 2),
        ):
            ticks.pop(0)()
            visibility = [event for event in window.events if event in ("show", "hide")]
            assert visibility[-1] == ("show" if visible else "hide"), (idle, window.events)
            assert len(power) == power_count, (idle, power)
        print(None)

    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert power == [(10_800_000, False), (200, True)], power
    print(None)


@pytest.mark.parametrize(
    "mode,session_type,running,power_available,expected_commands,expected_show",
    [
        ("--watch", "x11", False, True, [(10000, "off"), (400, "on"), (10100, "off"), (10100, "on")], False),
        ("--watch", "x11", True, True, [(10000, "off"), (400, "on"), (10100, "off"), (10100, "on")], False),
        ("--watch", "x11", True, False, [(10000, "off"), (10100, "off")], True),
        ("--watch", "wayland", True, True, [], True),
        ("--show", "x11", True, True, [], True),
    ],
)
def test_afk_display_standby(
    monkeypatch, tmp_path, mode, session_type, running, power_available, expected_commands, expected_show,
):
    """Exercise the CLI through two idle periods, a lost reading, and a wake.

    Parameters: monkeypatch - simulated graphical session; tmp_path - isolated tracker state; mode - CLI flag;
        session_type - desktop backend; running - whether an agent is running; power_available - DPMS request result;
        expected_commands - idle sample and DPMS mode for each request; expected_show - whether the dashboard appears.
    Returns: None.
    """
    print(
        f"monkeypatch={monkeypatch} tmp_path={tmp_path} mode={mode} session_type={session_type} "
        f"running={running} power_available={power_available} expected_commands={expected_commands} "
        f"expected_show={expected_show}"
    )
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_display_standby")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    idle = 9999
    ticks = []
    requests = []
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), mode])
    monkeypatch.setenv("XDG_SESSION_TYPE", session_type)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", lambda *args: [])
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))
    entries = [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}] if running else []
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": entries}))

    def run_power_command(argv, **kwargs):
        """Record a power request without contacting X11.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: the simulated process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        assert argv[:3] == ["xset", "dpms", "force"], argv
        requests.append((idle, argv[3]))
        result = subprocess.CompletedProcess(argv, 0 if power_available else 1)
        if kwargs.get("check"):
            result.check_returncode()
        print(result)
        return result

    def run_ticks():
        """Replay the watcher callback at the configured idle samples.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle
        for idle in (10000, 11000, None, 400, 7100, 10100):
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module.subprocess, "run", run_power_command)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert requests == expected_commands, requests
    assert ("show" in window.events) is expected_show, window.events
    print(None)



def test_afk_watch_uses_current_output_mute_delay(monkeypatch, tmp_path):
    """Exercise exact idle boundaries while changing the default output mute state.

    Parameters: monkeypatch - simulated graphical session and audio output; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_audio_policy")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = _ManualWindow()
    ticks, power = [], []
    idle, muted = 299999, True
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "read_x11_display_layout", lambda: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({
        "afk_timeout_seconds": 10800,
        "afk_muted_timeout_seconds": 300,
    }))

    def probe_mute(argv, **kwargs):
        """Simulate a pulse-compatible sink, including an unavailable query.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: the pactl mute status line.
        """
        print(f"argv={argv} kwargs={kwargs}")
        assert argv == ["env", "LC_ALL=C", "pactl", "get-sink-mute", "@DEFAULT_SINK@"], argv
        if muted is None:
            raise OSError("no default audio sink")
        result = "Mute: yes\n" if muted else "Mute: no\n"
        print(result)
        return result

    def execute(argv, **kwargs):
        """Record X11 power requests without changing the live desktop.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: a successful simulated process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        assert argv[:3] == ["xset", "dpms", "force"], argv
        power.append((idle, argv[3]))
        result = subprocess.CompletedProcess(argv, 0)
        print(result)
        return result

    def run_ticks():
        """Advance through muted and unmuted standby and wake transitions.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal idle, muted
        for idle, muted in (
            (300000, None), (10799999, False), (10800000, False), (200, False),
            (299999, True), (300000, True), (210, True),
        ):
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module.subprocess, "check_output", probe_mute)
    monkeypatch.setattr(module.subprocess, "run", execute)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()
    assert power == [(10800000, "off"), (200, "on"), (300000, "off"), (210, "on")], power
    print(None)



@pytest.mark.parametrize(
    "outcome",
    ["lost_mode", "healthy", "self_recovered", "different_monitor", "still_disconnected", "stale_serial",
     "unchanged", "rotated", "second_disconnect"],
)
def test_afk_wake_restores_reconnected_primary(monkeypatch, tmp_path, outcome):
    """Replay the X11 wake where the Samsung reconnects without its scanout mode.

    Parameters: monkeypatch - desktop and clock stand-ins; tmp_path - isolated tracker state; outcome - post-wake connection and mode sequence.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} outcome={outcome}")
    from types import SimpleNamespace

    module = _load_afk_module("acc_afk_wake")
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = _ManualWindow()
    ticks, power, applied = [], [], []
    window_calls = []
    snapshot = '{"42": [101, "kitty", [3900, 100, 800, 600]]}'
    elapsed = 0
    idle = 10_000
    main = ["DP-4", "SAM", "Odyssey G70B", "samsung"]
    other = ["HDMI-0", "SAM", "LU28R55", "side"]
    main_mode, other_mode = "3840x2160@120.000", "3840x2160@60.000"
    main_enabled = [main, [[main_mode, 3840, 2160, 120.0, 1.0, [1.0], {"is-current": {"type": "b", "data": True}}]], {}]
    main_inactive = [main, [[main_mode, 3840, 2160, 120.0, 1.0, [1.0], {}]], {}]
    other_enabled = [other, [[other_mode, 3840, 2160, 60.0, 1.0, [1.0], {"is-current": {"type": "b", "data": True}}]], {}]
    main_layout = [0, 0, 1.0, 0, True, [main], {}]
    other_layout = [3840, 0, 1.0, 3, False, [other], {}]
    other_only_layout = [0, 0, 1.0, 0, True, [other], {}]
    layout_properties = {"layout-mode": {"type": "u", "data": 2}}

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: _ManualCanvas()))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: idle)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module.time, "monotonic", lambda: float(elapsed))
    monkeypatch.setattr(window, "after", lambda delay, callback: ticks.append(callback))
    (tmp_path / "settings.json").write_text(json.dumps({"afk_timeout_seconds": 10}))

    def get_display_state(argv, **kwargs):
        """Return the cache state the display server would report at this time.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: typed Mutter reply as a JSON string.
        """
        print(f"argv={argv} kwargs={kwargs}")
        assert argv[0] == "busctl" and argv[-1] == "GetCurrentState", argv
        if elapsed == 0:
            assert power == [], power
            serial, monitors, layout = 20, [main_enabled, other_enabled], [main_layout, other_layout]
        elif outcome in ("unchanged", "rotated", "second_disconnect"):
            serial = 20 if outcome == "unchanged" else 24
            monitors, layout = [main_enabled, other_enabled], [main_layout, other_layout]
            if outcome == "rotated":
                layout = [main_layout, [3840, 0, 1.0, 0, False, [other], {}]]
            if outcome == "second_disconnect" and elapsed >= 7:
                serial = 26
                if elapsed == 7:
                    serial, monitors, layout = 25, [other_enabled], [other_only_layout]
        elif (outcome == "healthy"
              or (outcome == "self_recovered" and elapsed >= 4)
              or len(applied) > (outcome == "stale_serial")):
            serial, monitors, layout = 24, [main_enabled, other_enabled], [main_layout, other_layout]
        elif elapsed <= 2 or outcome == "still_disconnected":
            serial, monitors, layout = 21, [other_enabled], [other_only_layout]
        else:
            reconnected = main_inactive
            if outcome == "different_monitor":
                reconnected = [[*main[:3], "replacement"], main_inactive[1], {}]
            serial = 23 if outcome == "stale_serial" and applied else 22
            monitors, layout = [reconnected, other_enabled], [other_only_layout]
        result = json.dumps({
            "type": "ua((ssss)a(siiddada{sv})a{sv})a(iiduba(ssss)a{sv})a{sv}",
            "data": [serial, monitors, layout, layout_properties],
        })
        print(result)
        return result

    def execute(argv, **kwargs):
        """Capture DPMS or a temporary Mutter configuration request.

        Parameters: argv - external command and arguments; kwargs - subprocess options.
        Returns: successful simulated subprocess result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if str(argv[-1]).endswith("afk_windows.py"):
            window_calls.append((elapsed, kwargs["input"]))
            return_value = subprocess.CompletedProcess(argv, 0, snapshot, "")
            print(return_value)
            return return_value
        if argv[:3] == ["xset", "dpms", "force"]:
            power.append(argv[3])
        else:
            assert argv[0] == "busctl" and "ApplyMonitorsConfig" in argv, argv
            applied.append((elapsed, argv[argv.index("ApplyMonitorsConfig") + 1:]))
            if outcome == "stale_serial" and len(applied) == 1:
                raise subprocess.CalledProcessError(1, argv, stderr="The requested configuration is stale")
        result = subprocess.CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    def run_ticks():
        """Advance through one idle period and a delayed return of the primary.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal elapsed, idle
        for elapsed in range(1, 13):
            idle = 100
            ticks.pop(0)()
        print(None)

    monkeypatch.setattr(module.subprocess, "check_output", get_display_state)
    monkeypatch.setattr(module.subprocess, "run", execute)
    monkeypatch.setattr(window, "mainloop", run_ticks)
    module.main()

    assert power == ["off", "on"], power
    assert window_calls[:1] == [(0, "")], window_calls
    if outcome == "second_disconnect":
        assert window_calls == [(0, ""), (2, snapshot), (9, snapshot)]
    elif outcome in ("still_disconnected", "different_monitor", "unchanged", "rotated"):
        assert len(window_calls) == 1, window_calls
    else:
        assert len(window_calls) == 2, window_calls
        restored_at, data = window_calls[1]
        assert data == snapshot and restored_at >= 2, window_calls
        if applied:
            assert restored_at >= applied[-1][0] + 2, window_calls
        if outcome == "self_recovered":
            assert restored_at >= 5, window_calls
    expected_serials = {"lost_mode": ["22"], "stale_serial": ["22", "23"]}.get(outcome, [])
    assert [command[1] for _, command in applied] == expected_serials, applied
    for elapsed_at_apply, command in applied:
        assert elapsed_at_apply >= 4, applied
        assert command[0] == "uua(iiduba(ssa{sv}))a{sv}", command
        assert command[2:] == [
            "1", "2",
            "0", "0", "1.0", "0", "true", "1", "DP-4", main_mode, "0",
            "3840", "0", "1.0", "3", "false", "1", "HDMI-0", other_mode, "0", "0",
        ], command
    print(None)


def test_vibe_session_models_resolve_for_afk_cards(tmp_path):
    """Vibe registry rows contribute their model to the AFK overlay like codex rows.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_vibe_models", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    home = tmp_path / "vibe"
    root = home / "logs" / "session" / "unified" / "vibe-9"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"config": {"active_model": "mistral-large-4-0"}}), encoding="utf-8")
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"sessions": {
        "1": {"tmux_name": "one", "kind": "codex", "launch_command": ["codex", "-m", "gpt-6.1-terra"]},
        "2": {"tmux_name": "two", "kind": "vibe", "launch_command": ["vibe-acc", "--yolo", "prompt"],
              "launch_env": {"VIBE_ACTIVE_MODEL": "zai-glm-5-3-flash"}},
        "3": {"tmux_name": "three", "kind": "vibe", "runtime_session_id": "vibe-9",
              "launch_command": ["vibe-acc", "--yolo", "prompt"], "launch_env": {"VIBE_HOME": str(home)}},
    }}))
    models, _ = module.read_session_metadata(path, {"one", "two", "three"})
    assert models == {"one": "gpt-6.1-terra", "two": "zai-glm-5-3-flash", "three": "mistral-large-4-0"}, models
    assert module.display_model("vibe", models["two"]) == "GLM-5.3 Flash"
    assert module.display_model("vibe", models["three"]) == "Mistral Large 4"
    assert module.display_model("vibe", "unknown-model") == "unknown-model"
    print(None)


def test_afk_shows_vibe_reasoning_effort_from_session_journal(monkeypatch, tmp_path):
    """Render the vibe session's live thinking level as the colored effort label on the AFK card.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_vibe_effort", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"phase": "RUNNING", "tmux_name": "acc-vibe-one", "kind": "vibe"},
    ]}))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-afk" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions": {"1": {
        "tmux_name": "acc-vibe-one", "kind": "vibe", "runtime_session_id": "vibe-afk",
        "launch_env": {"VIBE_HOME": str(vibe_home)},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    high = next(call for call in calls if call.kwargs.get("text") == "HIGH")
    assert high.kwargs["fill"] == "#ffc64f"
    assert any("Mistral Large 4" in str(call.kwargs.get("text", "")) for call in calls)
    print(None)


def _load_indicator_with_stubbed_tk(name):
    """Load acc_afk_indicator, stubbing tkinter only when the real module is unavailable.

    Parameters: name - module name for importlib.
    Returns: the loaded module.
    """
    print(f"name={name}")
    import importlib.util
    import types
    try:
        import tkinter  # noqa: F401
    except ModuleNotFoundError:
        if "tkinter" not in sys.modules:
            tk_stub = types.ModuleType("tkinter")
            tk_stub.Canvas = type("Canvas", (), {})
            tk_stub.Tk = type("Tk", (), {})
            tk_stub.Toplevel = type("Toplevel", (), {})
            tk_stub.TclError = type("TclError", (Exception,), {})
            font_stub = types.ModuleType("tkinter.font")
            font_stub.Font = type("Font", (), {})
            tk_stub.font = font_stub
            sys.modules["tkinter"] = tk_stub
            sys.modules["tkinter.font"] = font_stub
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


def test_draw_daily_activity_records_hoverable_day_cells(monkeypatch):
    """Record one hit box per past or current day cell for the hover popup.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_day_cells")
    canvas = MagicMock()
    today = date.today()
    day = today.isoformat()
    future = (today + timedelta(days=1)).isoformat()
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    module.draw_daily_activity(canvas, {"daily": {"commits": {day: 3}, "tokens": {day: 1000}, "stars": {day: 1}, "minus_stars": {future: 9}}}, 600, 800, 1.0)
    cells = canvas._afk_day_cells
    keys = [box[4] for box in cells]
    assert day in keys and future not in keys
    assert all(box[4] <= day for box in cells)
    assert len(cells) == len({box[4] for box in cells}) <= 84
    weekday = (today.weekday() + 1) % 7
    cell_width = (800 - 2 * 48 - 46) / 12
    today_box = next(box for box in cells if box[4] == day)
    assert today_box[0] == 48 + 46
    assert today_box[1] == 600 + 32 + 20 + weekday * 22
    assert today_box[2] == today_box[0] + cell_width - 3
    assert today_box[3] == today_box[1] + 22 - 3
    print(None)


def test_day_cell_at_hit_tests_cell_boxes():
    """Return the hovered day cell box, or None outside every cell.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_day_cell_at")
    cells = [(10, 20, 50, 40, "2026-01-01"), (60, 20, 100, 40, "2026-01-02")]
    assert module.day_cell_at(cells, 30, 30)[4] == "2026-01-01"
    assert module.day_cell_at(cells, 100, 40)[4] == "2026-01-02"
    assert module.day_cell_at(cells, 55, 30) is None
    assert module.day_cell_at(cells, 5, 5) is None
    assert module.day_cell_at(None, 0, 0) is None
    print(None)


def test_harness_day_breakdown_splits_commits_by_runtime_share():
    """Attribute a day's commits to harnesses by runtime share with largest remainder.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_harness_breakdown")
    day = "2026-12-08"
    activity = {"daily": {
        "commits": {day: 5},
        "tokens": {day: 3000},
        "runtime_by_harness": {day: {
            "codex": {"seconds": 300, "label": "5:00", "color": "#ffbe85", "estimated": False},
            "vibe": {"seconds": 100, "label": "1:40", "color": "#ffd9a0", "estimated": True},
        }},
        "tokens_by_harness": {"codex": {day: 2000}, "vibe": {day: 1000}},
    }}
    rows = module.harness_day_breakdown(activity, day)
    assert [row["kind"] for row in rows] == ["codex", "vibe"]
    assert rows[0]["seconds"] == 300 and rows[0]["label"] == "5:00" and rows[0]["tokens"] == 2000
    assert rows[0]["estimated"] is False and rows[1]["estimated"] is True
    # 5 commits over a 300:100 runtime split give 4:1 by largest remainder.
    assert rows[0]["commits"] == 4 and rows[1]["commits"] == 1
    assert rows[0]["commits_estimated"] is True
    # Without any runtime the token share carries the attribution instead.
    token_only = {"daily": {"commits": {day: 2}, "tokens_by_harness": {"codex": {day: 3000}, "vibe": {day: 1000}}}}
    token_rows = module.harness_day_breakdown(token_only, day)
    assert token_rows[0]["commits"] == 2 and token_rows[1]["commits"] == 0
    # With neither runtime nor tokens, commits stay unattributed.
    empty = module.harness_day_breakdown({"daily": {"commits": {day: 2}}}, day)
    assert empty == []
    print(None)


def test_star_day_details_names_actors_per_repo():
    """List who starred and unstarred each repository on the hovered day.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_star_details")
    activity = {"projects": {
        "/home/x/other": {"slug": "", "star_actors": {"2026-12-08": {"added": [], "removed": ["d"]}}},
        "/home/x/proj": {"slug": "owner/proj", "star_actors": {"2026-12-08": {"added": ["b", "a"], "removed": ["c"]}}},
        "/home/x/quiet": {"slug": "owner/quiet", "star_actors": {"2026-12-08": {"added": [], "removed": []}}},
    }}
    rows = module.star_day_details(activity, "2026-12-08")
    assert rows == [
        {"repo": "other", "added": [], "removed": ["d"]},
        {"repo": "owner/proj", "added": ["a", "b"], "removed": ["c"]},
    ]
    assert module.star_day_details(activity, "2026-12-09") == []
    print(None)


def test_day_detail_lines_compose_popup_content():
    """Compose the popup header, totals, star actors and per-harness rows for one day.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from datetime import date
    module = _load_indicator_with_stubbed_tk("afk_day_lines")
    day = "2026-12-08"
    activity = {
        "daily": {
            "commits": {day: 5}, "tokens": {day: 3000},
            "runtime": {day: {"seconds": 400, "label": "6:40", "color": "#ffce8f", "estimated": False}},
            "runtime_by_harness": {day: {"codex": {"seconds": 300, "label": "5:00", "color": "#ffbe85", "estimated": False}}},
            "tokens_by_harness": {"codex": {day: 2000}},
        },
        "projects": {"/home/x/proj": {"slug": "owner/proj", "star_actors": {day: {"added": ["a", "b"], "removed": ["c"]}}}},
    }
    lines = module.day_detail_lines(activity, day)
    texts = [text for text, _color, _bold in lines]
    assert texts[0] == date(2026, 12, 8).strftime("%a %Y-%m-%d")
    assert texts[1] == "commits 5  ·  tokens 3K  ·  time 6:40"
    assert "★ owner/proj  +a, +b" in texts
    assert "✖ owner/proj  -c" in texts
    header = next(text for text in texts if "HARNESS" in text)
    assert header is not None
    row = next(text for text in texts if text.startswith("CODEX"))
    assert "5:00" in row and "2K" in row and "~5" in row
    colors = {text: color for text, color, _bold in lines}
    assert colors["★ owner/proj  +a, +b"] == "#f6cf53"
    assert colors["✖ owner/proj  -c"] == "#ff6b6b"
    empty = module.day_detail_lines({}, "2026-12-08")
    assert empty[-1][0] == "no activity recorded"
    print(None)


def test_day_motion_handler_shows_instant_half_opacity_popup(monkeypatch):
    """Show a 50%-opacity popup instantly on cell hover and hide it off the cells.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from datetime import date
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_day_popup")
    canvas = MagicMock()
    window = MagicMock()
    popup = MagicMock()
    popup.winfo_reqwidth.return_value = 260
    popup.winfo_reqheight.return_value = 120
    tk_mock = MagicMock()
    tk_mock.Toplevel.return_value = popup
    monkeypatch.setattr(module, "tk", tk_mock)
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    canvas.winfo_screenwidth.return_value = 1920
    canvas.winfo_screenheight.return_value = 1080
    canvas.winfo_rootx.return_value = 0
    canvas.winfo_rooty.return_value = 0
    day = date.today().isoformat()
    cell = (94.0, 700.0, 150.0, 719.0, day)
    canvas._afk_day_cells = [cell]
    canvas._afk_activity = {"daily": {"commits": {day: 2}}}
    handler = module.make_day_motion_handler(window, canvas)
    event = MagicMock()
    event.x, event.y = 100.0, 710.0
    handler(event)
    tk_mock.Toplevel.assert_called_once_with(window)
    popup.overrideredirect.assert_called_once_with(True)
    popup.attributes.assert_any_call("-topmost", True)
    popup.attributes.assert_any_call("-alpha", 0.5)
    assert module.DAY_POPUP_ALPHA == 0.5
    assert canvas._afk_day_popup is popup
    assert canvas._afk_popup_day == day
    # Above the cell, horizontally clamped to the screen: 122-130 -> 4, 700-120-8.
    assert popup.geometry.call_args.args[0] == "260x120+4+572"
    handler(event)
    assert tk_mock.Toplevel.call_count == 1
    event.x, event.y = 500.0, 710.0
    handler(event)
    popup.destroy.assert_called_once()
    assert canvas._afk_day_popup is None
    assert canvas._afk_popup_day is None
    print(None)


def test_reanchor_day_popup_hides_when_cell_disappears():
    """Hide an open popup after a redraw that no longer contains its day cell.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_reanchor")
    canvas = MagicMock()
    popup = MagicMock()
    canvas._afk_day_popup = popup
    canvas._afk_popup_day = "2026-12-08"
    canvas._afk_day_cells = []
    assert module.reanchor_day_popup(MagicMock(), canvas) is None
    popup.destroy.assert_called_once()
    assert canvas._afk_day_popup is None
    print(None)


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


def test_status_hotkey_reuses_preloaded_watcher(monkeypatch, tmp_path):
    """Toggle the prepared frame through the installed launcher and dismiss on focus loss.

    Parameters: monkeypatch - isolated desktop adapters, tmp_path - private runtime and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import socket
    import time
    from types import SimpleNamespace
    from unittest.mock import patch

    monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", "10")
    module = _load_afk_module("afk_resident")
    window, canvas = _ManualWindow(), _ManualCanvas()
    monkeypatch.setattr(module, "TkCanvas", _ManualCanvas)
    monkeypatch.setattr(module, "enable_smooth_text", lambda canvas: None)
    frames, handlers, timers = [], [], []
    window.createfilehandler = lambda *args: handlers.append(args)
    window.deletefilehandler = lambda *args: None
    window.after = lambda delay, callback: timers.append((delay, callback))
    monkeypatch.setattr(module.tk, "Tk", lambda: window)
    monkeypatch.setattr(module.tk, "Canvas", lambda *a, **k: canvas)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda **kw: "Song")
    monkeypatch.setattr(module, "draw_dashboard", lambda _, snapshot, size: frames.append(snapshot))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    state = tmp_path / "agent_status_snapshot.json"
    state.write_text('{"entries":[{"tmux_name":"acc-one","phase":"RUNNING"}]}')
    launcher = _status_launcher()

    def exercise():
        """Send hotkey requests between timer ticks and check mapping without redraws.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        assert "show" not in window.events
        assert frames and frames[-1]["entries"][0]["tmux_name"] == "acc-one"
        assert frames[-1]["spotify_title"] == "Song"
        (source, mask, callback), = handlers
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.sendto(b"toggle-extra", source.getsockname())
            callback(source, mask)
        assert "show" not in window.events
        for expected in ("show", "hide", "show"):
            before = len(window.events)
            subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
            callback(source, mask)
            assert expected in window.events[before:]
            assert len(frames) == 1
        assert window.focused and ("-alpha", 0.95) in window.events
        state.write_text('{"entries":[]}')
        timers.pop(0)[1]()
        deadline = time.monotonic() + 2
        while len(frames) == 1 and time.monotonic() < deadline:
            delay, refresh = min(timers)
            timers.remove((delay, refresh))
            time.sleep(delay / 1000)
            refresh()
        assert frames[-1]["entries"] == [] and window.events.count("hide") == 2
        window.handlers["<FocusOut>"](None)
        assert window.events[-1] == "hide" and not window.destroyed
        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
        callback(source, mask)
        assert window.events[-2:] == ["focus_force", ("overrideredirect", True)]
        canvas._afk_card_regions = [(0, 0, 20, 20, {"note_id": "note-42"})]
        with patch.object(module.subprocess, "Popen") as spawn:
            canvas.handlers["<Button-1>"](SimpleNamespace(x=10, y=10))
            assert spawn.call_args.args[0][1:] == ["--note-id", "note-42"]
        assert window.events[-1] == "hide" and not window.destroyed

        # A dashboard already mapped by the idle timer must also toggle off.
        state.write_text('{"entries":[{"tmux_name":"acc-one","phase":"RUNNING"}]}')
        monkeypatch.setattr(module, "idle_milliseconds", lambda: 60000)
        now = time.monotonic()
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now + 60))
        timers.pop(0)[1]()
        assert window.events[-1] == ("-alpha", 0.8)
        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
        callback(source, mask)
        assert window.events[-1] == "hide"
        print(None)

    window.mainloop = exercise
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    module.main()
    print(None)


def test_hotkey_takes_and_releases_real_x11_focus(monkeypatch, tmp_path):
    """Verify click-away dismissal on an isolated X server with another focused window.

    Parameters: monkeypatch - desktop and tracker isolation, tmp_path - private runtime.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import ctypes
    import shutil
    import time
    import tkinter as tk

    if not shutil.which("Xvfb") or not shutil.which("xdotool"):
        pytest.skip("Xvfb and xdotool are required for isolated focus changes")
    module = _load_afk_module("afk_real_focus")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda **kw: None)
    launcher = _status_launcher()
    with subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp"], stdout=subprocess.PIPE) as server:
        try:
            display = server.stdout.readline().decode().strip()
            assert display.isdigit()
            monkeypatch.setenv("DISPLAY", ":" + display)
            root = tk.Tk()
            root.withdraw()
            other = tk.Tk()
            other.update()
            focus = ["xdotool", "windowfocus", str(other.winfo_id())]
            subprocess.run(focus, check=True)
            root.update()
            monkeypatch.setattr(module.tk, "Tk", lambda: root)

            def exercise():
                """Open the resident dashboard then move X focus away.

                Parameters: none.
                Returns: None.
                """
                print("parameters=none")
                subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                root.update()
                assert root.winfo_viewable()
                for during_grab in (True, False):
                    # Simulate the desktop's shortcut grab on our private X server.
                    x11 = ctypes.CDLL("libX11.so.6")
                    x11.XOpenDisplay.restype = ctypes.c_void_p
                    connection = ctypes.c_void_p(x11.XOpenDisplay(None))
                    assert connection
                    try:
                        assert x11.XGrabKeyboard(connection, other.winfo_id(), False, 1, 1, 0) == 0
                        root.update()
                        assert root.winfo_viewable(), "temporary shortcut grab hid the dashboard"
                        if during_grab:
                            subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                            root.update()
                        x11.XUngrabKeyboard(connection, 0)
                        x11.XSync(connection, False)
                        root.update()
                    finally:
                        x11.XCloseDisplay(connection)
                    if not during_grab:
                        subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                        root.update()
                    assert not root.winfo_viewable(), "shortcut reopened the dashboard"
                    subprocess.run(["bash", "-c", launcher], check=True, timeout=3)
                    root.update()
                    assert root.winfo_viewable()
                subprocess.run(focus, check=True)
                deadline = time.monotonic() + 0.5
                while root.winfo_viewable() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.005)
                assert not root.winfo_viewable()
                assert root.winfo_exists()
                print(None)

            root.mainloop = exercise
            try:
                module.watch()
            finally:
                other.destroy()
                root.destroy()
        finally:
            server.terminate()
    print(None)


def test_dashboard_pins_questions_while_other_cards_page(monkeypatch):
    """Keep the live question clickable above every page with six usage rows.

    Parameters: monkeypatch - controlled page clock, quota rows and icons.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock

    module = _load_afk_module("afk_pinned_questions")
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "codex_limit_lines", lambda *args: [("Account", "#fff", [])] * 6)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: MagicMock(measure=lambda text: len(text) * 7))
    question = {"title": "Select a name", "kind": "antigravity", "workspace": 5,
                "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    tasks = [{"title": f"Running {i}", "phase": "RUNNING"} for i in range(12)]
    snapshot = {"entries": tasks + [question], "daily_activity": {"daily": {"runtime": {"total": 60}}}}
    seen = set()
    positions = set()
    for tick in range(0, 40, 8):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        cards = module.draw_dashboard(canvas, snapshot, (3456, 1944))
        assert len(cards) > 1 and cards[0][4] is question, tick
        positions.add(cards[0][:4])
        footer_top = next(call.args[1] for call in canvas.create_text.call_args_list
                          if call.kwargs.get("text", "").startswith("STARS GAINED"))
        for _, top, _, bottom, row in cards[1:]:
            assert cards[0][3] < top < bottom <= footer_top
            seen.add(row["title"])
    assert len(positions) == 1
    assert seen == {task["title"] for task in tasks}
    print(None)
