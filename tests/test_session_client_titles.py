"""Public session title effects against isolated client and terminal fixtures."""

from pathlib import Path
import subprocess
import sys

import pytest

import tracker_sessions as sessions


def test_tmux_title_round_trip(tmp_path, monkeypatch):
    """Update an attached pane and normalize its displayed title on read.
    Parameters: tmp_path - isolated tools and terminal; monkeypatch - scoped tool lookup.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tool = tmp_path / "tmux"
    tool.write_text(r"""#!/bin/sh
cd "$PATH" || exit 1
case "$1" in
    set-option) echo "$@" > option ;;
    rename-window) echo "$@" > rename ;;
    display-message) [ "$4" = '=acc-one:' ] || exit 1
                     printf 'new\t title\n' ;;
    list-clients) printf 'bad\nacc-one\tbad\tignored\nacc-other\t7\tother\nacc-one\t99999999\tterminal\n' ;;
    *) exit 1 ;;
esac
""")
    tool.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    sessions.apply_session_window_title("acc-one", " new\t title\x07 ")
    assert (tmp_path / "option").read_text() == "set-option -t acc-one automatic-rename off\n"
    assert (tmp_path / "rename").read_text() == "rename-window -t acc-one new title\n"
    assert (tmp_path / "terminal").read_bytes() == b"\x1b]2;new title\x07"
    assert not (tmp_path / "other").exists()
    assert sessions.current_tmux_window_name("  =acc-one: ") == "new title"
    assert sessions.current_tmux_window_name("missing") == ""
    tool.unlink()
    assert sessions.current_tmux_window_name("acc-one") == ""
    sessions.set_tmux_window_title("acc-one", "missing")
    print(None)


@pytest.mark.parametrize("exit_code", [0, 1])
def test_kitty_title_delivery(tmp_path, monkeypatch, exit_code):
    """Only fall back to OSC when the client command fails.
    Parameters: tmp_path - isolated tools; monkeypatch - fake client; exit_code - kitten exit status.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} exit_code={exit_code}")
    tool = tmp_path / "kitty"
    tool.write_text(f'#!/bin/sh\necho "$@" > "$PATH/args"\nexit {exit_code}\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(sessions, "_environ_from_pid", lambda pid: {"KITTY_WINDOW_ID": " 7 "})
    tty = tmp_path / "tty"
    assert sessions._set_kitty_title_for_client(42, str(tty), "  new\n title ")
    assert (tmp_path / "args").read_text().strip() == (
        f"@ kitten --match id:7 {Path(sessions.__file__).with_name('kitty_session_title.py')} new title"
    )
    if exit_code:
        assert tty.read_bytes() == b"\x1b]2;new title\x07"
    else:
        assert not tty.exists()
    print(None)


def test_client_environment():
    """Preserve values containing equals signs and tolerate a client exiting.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE,
                          env={"WINDOWID": "3=4"}) as child:
        try:
            assert sessions._environ_from_pid(child.pid)["WINDOWID"] == "3=4"
        finally:
            child.communicate(b"\n", timeout=5)
    assert sessions._environ_from_pid(child.pid) == {}
    print(None)
