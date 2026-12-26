"""test_afk_indicator checks: cli scenarios (split from tests/test_afk_indicator.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _install_fake_command,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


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
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path), "PYTHONPATH": os.pathsep.join(sys.path)}, capture_output=True, text=True)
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
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path), "PYTHONPATH": os.pathsep.join(sys.path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "No agents" in result.stdout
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
# The native program has its own tests; this PATH has no Rust toolchain.
acc_install_rust_tool() { :; }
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
    env = {**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path)}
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
    env = {**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path)}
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
    result = subprocess.run([sys.executable, str(SCRIPT.parent / "codex-agent-tracker"), "afk-time"], env={**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0
    assert "20 seconds" in result.stdout
    assert "DO_NOT_EXPOSE" not in result.stdout + result.stderr
    print(None)


def test_primary_monitor_geometry(monkeypatch, tmp_path):
    """Place the indicator on the primary monitor rather than the origin screen.

    Parameters: monkeypatch - isolated PATH fixture; tmp_path - fake command directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    commands = tmp_path / "bin"
    commands.mkdir()
    body = r"""import os, sys
assert sys.argv[1:] == ["--current"]
os.write(1, b"DP-0 connected 3840x2160+0+0\nDP-4 connected primary 3840x2160+0+2160\n")
"""
    _install_fake_command(commands, "xrandr", body)
    monkeypatch.setenv("PATH", f"{commands}:/usr/bin:/bin")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_geometry", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.primary_geometry() == "3840x2160+0+2160"
    print(None)


def test_short_afk_command_and_help(tmp_path):
    """Set, query, reset and describe AFK delay with its short command.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPT.parent / "codex-agent-tracker"
    env = {**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path)}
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
    env = {**os.environ, "HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path / "state")}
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
# The native program has its own tests; this PATH has no Rust toolchain.
acc_install_rust_tool() { :; }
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
