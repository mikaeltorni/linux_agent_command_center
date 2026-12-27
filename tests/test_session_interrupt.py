"""Exercise Ctrl+C through an attached tmux client, including root bindings."""

import json
import os
import pty
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tracker_sessions import build_persistent_shell_command

ROOT = Path(__file__).resolve().parents[1]


def wait_for_screen(tmux, marker):
    """Wait for output in the test pane.
    Parameters: tmux - private server command, marker - expected screen text.
    Returns: None.
    """
    print(f"tmux={tmux} marker={marker}")
    deadline = time.monotonic() + 6
    while True:
        screen = subprocess.check_output([*tmux, "capture-pane", "-p"], text=True)
        if marker in screen:
            break
        assert time.monotonic() < deadline, screen
        time.sleep(0.05)
    print(None)


@pytest.mark.parametrize("kind", ["codex", "qwen"])
def test_interrupt_keeps_agent_open(tmp_path, monkeypatch, kind):
    """Exercise idle taps, a cancellation burst, explicit exit and shell SIGINT.
    Parameters: tmp_path - isolated files, monkeypatch - environment, kind - ACC runtime.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind}")
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("HOME", str(tmp_path))
    tmux = ["tmux", "-S", str(tmp_path / "socket"), "-f", "/dev/null"]
    agent = tmp_path / "agent.py"
    agent.write_text(r"""#!/usr/bin/env python3
import os, sys, tty, termios, time
saved = termios.tcgetattr(0)
tty.setraw(0)
busy = False
try:
    print("READY", flush=True)
    while True:
        key = os.read(0, 1)
        if key == b"r":
            busy = True
            print("\r\n• Working (1s • esc to interrupt)" if len(sys.argv) == 1 else "BUSY", flush=True)
        elif key == b"\x03":
            if not busy:
                break
            busy = False
            time.sleep(0.35)  # The footer can outlive cancellation.
            print("\033[2J\033[HCANCELLED", flush=True)
        elif key == b"q":
            break
        else:
            print("ACK-" + key.decode(), flush=True)
finally:
    termios.tcsetattr(0, termios.TCSANOW, saved)
""")
    agent.chmod(0o700)
    command = build_persistent_shell_command([
        sys.executable, str(ROOT / "scripts/codex-agent-tracker"), "session-exec",
        "--kind", kind, "--project", str(ROOT), "--env-json", "{}", "--",
        str(agent),
    ])
    master, slave = pty.openpty()
    name = f"acc-{kind}-123456789abc"
    snapshot = Path(os.environ["ACC_TRACKER_STATE_DIR"]) / "agent_status_snapshot.json"
    snapshot.parent.mkdir(exist_ok=True)
    row = {"phase": "RUNNING", "active_turn": True}
    snapshot.write_text(json.dumps({"by_tmux": {name: row, "another": row}}))
    os.utime(snapshot, (1, 1))
    try:
        subprocess.run([*tmux, "new-session", "-ds", name, "bash", "-lc", command], check=True)
        with subprocess.Popen([*tmux, "attach", "-t", name], stdin=slave, stdout=slave,
                              stderr=slave) as client:
            try:
                wait_for_screen(tmux, "READY")
                os.write(master, b"\x03\x03a")
                wait_for_screen(tmux, "ACK-a")
                os.write(master, b"r")
                if kind == "qwen":
                    wait_for_screen(tmux, "BUSY")
                    snapshot.write_text(json.dumps({"by_tmux": {name: row}}))
                else:
                    wait_for_screen(tmux, "Working (1s")
                os.write(master, b"\x03\x03b")
                wait_for_screen(tmux, "CANCELLED")
                wait_for_screen(tmux, "ACK-b")
                snapshot.write_text(json.dumps({"by_tmux": {
                    name: {"phase": "DONE", "active_turn": True}, "another": row,
                }}))
                time.sleep(1.6)
                os.write(master, b"\x03c")
                wait_for_screen(tmux, "ACK-c")
                os.write(master, b"q")
                wait_for_screen(tmux, "[acc] Agent exited (0)")
                os.write(master, b"sleep 30\r")
                time.sleep(0.3)
                os.write(master, b"\x03")
                time.sleep(0.3)
                os.write(master, b"echo SHELL-$((2+2))\r")
                wait_for_screen(tmux, "SHELL-4")
            finally:
                client.kill()
    finally:
        subprocess.run([*tmux, "kill-server"], check=False)
        os.close(slave)
        os.close(master)
    print(None)


def test_interrupt_binding_preserves_user_command(tmp_path, monkeypatch):
    """Wrap the existing binding only once on an isolated tmux server.
    Parameters: tmp_path - socket and home; monkeypatch - scoped tmux environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from tracker_sessions import install_interrupt_guard

    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    tmux = ["tmux", "-f", "/dev/null"]
    subprocess.run([*tmux, "new-session", "-ds", "other"], check=True, timeout=5)
    try:
        subprocess.run([*tmux, "bind-key", "-n", "C-c", "display-message", "keep-me"],
                       check=True, timeout=5)
        read = [*tmux, "list-keys", "-T", "root", "C-c"]
        install_interrupt_guard()
        binding = subprocess.check_output(read, text=True, timeout=5)
        assert "display-message keep-me" in binding
        assert "tracker_sessions.py" in binding
        install_interrupt_guard()
        assert subprocess.check_output(read, text=True, timeout=5) == binding
    finally:
        subprocess.run([*tmux, "kill-server"], check=False, timeout=5)
    print(None)


@pytest.mark.parametrize("row,expected", [
    ({"phase": "ATTN", "run_active": True}, True),
    ({"phase": "RUNNING", "active_turn": 1}, False),
    ({"phase": "DONE", "active_turn": True}, False),
])
def test_published_turn_scope(tmp_path, monkeypatch, row, expected):
    """Use only fresh boolean evidence belonging to the caller's session.
    Parameters: tmp_path - isolated snapshot; monkeypatch - tracker root override;
        row - synthetic activity fields; expected - eligible while fresh.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} row=<fixture> expected={expected}")
    from tracker_sessions import published_turn_active

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    snapshot = tmp_path / "agent_status_snapshot.json"
    snapshot.write_text(json.dumps({"by_tmux": {"mine": row}}))
    assert published_turn_active("mine") is expected
    assert not published_turn_active("other")
    os.utime(snapshot, (1, 1))
    assert not published_turn_active("mine")
    print(None)
