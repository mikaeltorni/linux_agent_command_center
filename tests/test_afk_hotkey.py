"""Public checks for the AFK status hotkey program."""

import json
import os
import subprocess

import pytest

from rust_tools import tool_path

KEYS = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"
LISTED = """org.gnome.shell.keybindings toggle-message-tray ['<Super>v', '<Super>m']
org.gnome.desktop.wm.keybindings switch-to-workspace-1 ['<Super>1']
org.gnome.desktop.wm.keybindings panel-main-menu ['<Super><Shift>a', '<Alt>F2']
"""
# A gsettings that answers from the files of its own folder.
GSETTINGS = """#!/bin/sh
here=${0%/*}
case "$1 $2 $3" in
  "list-recursively  ") cat "$here/listed" ;;
  "get org.gnome.settings-daemon.plugins.media-keys custom-keybindings") cat "$here/slots" ;;
  *) slot=${2%/}; cat "$here/slot-${slot##*/}" ;;
esac
"""


@pytest.fixture
def hotkey(tmp_path, monkeypatch):
    """Prepare a fake GNOME with custom shortcuts and an empty state folder.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: a function that runs the program with arguments and environment changes.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "gsettings").write_text(GSETTINGS)
    (folder / "gsettings").chmod(0o755)
    (folder / "listed").write_text(LISTED)
    (folder / "slots").write_text(f"['{KEYS}/agent-sessions/', '{KEYS}/window-select-1/', '{KEYS}/acc-afk-status/']\n")
    (folder / "slot-agent-sessions").write_text("'<Super>s'\n")
    (folder / "slot-window-select-1").write_text("'<Control><Super>q'\n")
    (folder / "slot-acc-afk-status").write_text("'<Super>f'\n")
    monkeypatch.delenv("ACC_AFK_STATUS_HOTKEY", raising=False)
    program = tool_path("acc-afk-hotkey")

    def run(*arguments, **environment):
        """Run the program.

        Parameters: arguments - command line; environment - variables to set.
        Returns: exit status and printed lines.
        """
        print(f"arguments={arguments} environment={environment}")
        done = subprocess.run(
            [program, *arguments], capture_output=True, text=True, timeout=30,
            env={**os.environ, "PATH": f"{folder}:/usr/bin:/bin", "ACC_TRACKER_STATE_DIR": str(tmp_path), **environment},
        )
        result = done.returncode, done.stdout.split()
        print(result, done.stderr)
        return result

    print(run)
    return run


def test_scan_counts_other_slots_but_not_its_own(hotkey):
    """Built-in and custom shortcuts count; the AFK shortcut itself does not.

    Parameters: hotkey - program runner.
    Returns: None.
    """
    print(f"hotkey={hotkey}")
    assert hotkey("scan") == (0, ["a", "m", "q", "s", "v"])
    print(None)


@pytest.mark.parametrize("used, expected", [
    ("", "x"), ("x", "z"), ("xz", "c"), ("xzcv", "s"), ("xzcvs", "f"), ("abcefghijklmnopqrstuvwxy", "z"),
    ("abcefghijklmnopqrstuvwxyz", None),
])
def test_default_is_the_closest_free_letter(hotkey, tmp_path, used, expected):
    """The nearest free letter wins and the reserved d never does.

    Parameters: hotkey - program runner; tmp_path - its folder; used - taken letters; expected - chosen letter.
    Returns: None.
    """
    print(f"hotkey={hotkey} tmp_path={tmp_path} used={used} expected={expected}")
    (tmp_path / "bin/listed").write_text("".join(f"k ['<Super>{letter.upper()}']\n" for letter in used))
    (tmp_path / "bin/slots").write_text("@as []\n")
    assert hotkey("default") == ((0, [f"<Super>{expected}"]) if expected else (1, []))
    print(None)


@pytest.mark.parametrize("requested, saved, expected", [
    ("<Super>b", "<Super>k", "<Super>b"),
    ("super+shift+t", None, "<Super><Shift>t"),
    (" ctrl + alt + F5 ", None, "<Control><Alt>F5"),
    ("<Super><Shift>d", None, "<Super><Shift>d"),
    ("auto", "<Super>k", "<Super>k"),
    ("", " super+k ", "<Super>k"),
    ("", "<Super>d", "<Super>x"),
    ("", "not a binding", "<Super>x"),
    ("", 5, "<Super>x"),
    ("", None, "<Super>x"),
    ("<Super>d", "<Super>k", None),
    ("super+D", None, None),
    ("<broken", "<Super>k", None),
    ("super+", None, None),
    ("+", None, None),
    ("super", None, None),
])
def test_resolve_prefers_the_request_then_the_saved_shortcut(hotkey, tmp_path, requested, saved, expected):
    """A wrong request fails, a wrong saved value falls back to the default.

    Parameters: hotkey - program runner; tmp_path - state folder; requested - variable; saved - setting;
        expected - shortcut, None for a failure.
    Returns: None.
    """
    print(f"hotkey={hotkey} tmp_path={tmp_path} requested={requested!r} saved={saved!r} expected={expected}")
    if saved is not None:
        (tmp_path / "settings.json").write_text(json.dumps({"afk_status_hotkey": saved}))
    found = hotkey("resolve", ACC_AFK_STATUS_HOTKEY=requested)
    assert found == ((0, [expected]) if expected else (1, []))
    print(None)


def test_persist_keeps_other_settings_and_recovers_damaged_settings(hotkey, tmp_path):
    """Saving changes one key; a malformed shortcut changes nothing and damaged settings are replaced.

    Parameters: hotkey - program runner; tmp_path - state folder.
    Returns: None.
    """
    print(f"hotkey={hotkey} tmp_path={tmp_path}")
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"other": True, "afk_timeout_seconds": 60}))
    assert hotkey("persist", "super+t") == (0, ["<Super>t"])
    expected = {"afk_status_hotkey": "<Super>t", "afk_timeout_seconds": 60, "other": True}
    assert settings.read_text() == json.dumps(expected, indent=2, sort_keys=True) + "\n"
    assert hotkey("persist", "<Super") == (1, [])
    assert json.loads(settings.read_text()) == expected
    settings.write_text("{broken")
    assert hotkey("resolve") == (0, ["<Super>x"])
    assert hotkey("persist", "<Super>y") == (0, ["<Super>y"])
    assert json.loads(settings.read_text()) == {"afk_status_hotkey": "<Super>y"}
    print(None)


@pytest.mark.parametrize("arguments", [(), ("unknown",), ("persist",), ("scan", "extra")])
def test_wrong_command_line_prints_usage(hotkey, arguments):
    """A wrong command line ends with status 2.

    Parameters: hotkey - program runner; arguments - command line.
    Returns: None.
    """
    print(f"hotkey={hotkey} arguments={arguments}")
    assert hotkey(*arguments) == (2, [])
    print(None)
