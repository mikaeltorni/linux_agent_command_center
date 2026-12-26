"""test_agent_sessions checks: spawn_terminal scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


def test_spawn_terminal_uses_provider_class_for_kitty(monkeypatch):
    """A new Kitty process must receive the class backing its provider icon."""
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "ensure_provider_window_icon",
        lambda kind: f"kitty-acc-agent-{kind}",
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-qwen-test",
        title="Qwen task",
        kind="qwen",
    ) == 0
    assert launched
    assert launched[0][:3] == ["kitty", "--class", "kitty-acc-agent-qwen"]
    assert "--title" not in launched[0]
    assert "Qwen task" in launched[0][-1]


def test_antigravity_launch_spawns_branded_kitty_like_codex(monkeypatch, tmp_path):
    """Antigravity CLI launches must open a provider-classed Kitty window like Codex.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated XDG data home.
    Returns: None after asserting both antigravity and codex pass --class kitty-acc-agent-<kind>.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    for kind in ("codex", "antigravity"):
        assert tracker_sessions.should_attach_in_new_terminal(
            launch_env={"KBW_NOTES_FILE": "/tmp/notes.json"},
            kind=kind,
            window_class="kitty",
            root=tmp_path,
        ) is True
        assert tracker_sessions.spawn_terminal_with_command(
            f"exec tmux attach -t acc-{kind}-test",
            title=f"{kind} task",
            kind=kind,
        ) == 0

    assert launched[0][:3] == ["kitty", "--class", "kitty-acc-agent-codex"]
    assert launched[1][:3] == ["kitty", "--class", "kitty-acc-agent-antigravity"]
    print(None)


def test_spawn_terminal_can_close_kitty_when_command_finishes(monkeypatch):
    """Temporary picker windows opt into Kitty's child-exit close behavior."""
    launched: list[list[str]] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "ensure_provider_window_icon",
        lambda _kind: "kitty-acc-agent-codex",
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "agent-command-center transfer-menu --source-session source-id",
        title="Transfer task",
        kind="codex",
        close_on_child_exit=True,
    ) == 0
    assert launched[0][:5] == [
        "kitty",
        "--class",
        "kitty-acc-agent-codex",
        "--override",
        "close_on_child_death=yes",
    ]
    assert "--title" not in launched[0]
    assert "Transfer task" in launched[0][-1]


def test_spawn_terminal_routes_project_monitor_after_kitty_maps(monkeypatch):
    """Route a new terminal to its project regardless of the issuing desktop.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(
        monkeypatch, ProjectPlacement(workspace=2, monitor=4, tile="right")
    )

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
        launch_env={"KBW_NOTES_FILE": "/notes.json"},
    ) == 0
    assert placed == [(731, 2, 4, "right")]
    print(None)


def test_spawn_terminal_routes_workspace_without_a_monitor_row(monkeypatch):
    """A workspace-only project routes new windows from WS2 to its WS5.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement(workspace=5))

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
    ) == 0
    assert placed == [(731, 5, None, None)]
    print(None)


def test_spawn_terminal_keeps_project_workspace_when_the_view_is_unknown(monkeypatch):
    """Use the project workspace when the viewed desktop cannot be read.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement(workspace=5), desktop="")

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/repo",
    ) == 0
    assert placed == [(731, 5, None, None)]
    print(None)


def test_spawn_terminal_skips_placement_for_untagged_project(monkeypatch):
    """An untagged project retains location but still grids the new window."""
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement())

    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        project_path="/other",
    ) == 0
    assert placed == [(731, None, None, None)]


def test_transfer_source_workspace_reads_attached_x11_window(monkeypatch):
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/xdotool")
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _name: [(42, "/dev/pts/1")])
    monkeypatch.setattr(tracker_sessions, "_environ_from_pid", lambda _pid: {"WINDOWID": "12345"})
    commands = []
    monkeypatch.setattr(tracker_sessions.subprocess, "run", lambda argv, **_kw: (
        commands.append(argv) or subprocess.CompletedProcess(argv, 0, "3\n", "")
    ))
    assert tracker_sessions._transfer_source_workspace({"ACC_TRANSFER_SOURCE_TMUX": "acc-codex-old"}) == 4
    assert commands == [["/usr/bin/xdotool", "get_desktop_for_window", "12345"]]


def test_transfer_terminal_uses_source_workspace_when_project_is_untagged(monkeypatch):
    """An unassigned transfer retains its source workspace rather than the view.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    placed = _stub_spawn_placement(monkeypatch, ProjectPlacement())
    monkeypatch.setattr(tracker_sessions, "_transfer_source_workspace", lambda _env: 4)
    assert tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-new",
        project_path="/other",
        launch_env={"ACC_TRANSFER_SOURCE_TMUX": "acc-codex-old"},
    ) == 0
    assert placed == [(731, 4, None, None)]
    print(None)


def test_close_launching_kitty_window_targets_only_source_pane(monkeypatch):
    """CLI handoff should close its own Kitty id through its own listen socket."""
    launched: list[list[str]] = []
    monkeypatch.setenv("KITTY_WINDOW_ID", "73")
    monkeypatch.setenv("KITTY_LISTEN_ON", "unix:@source-kitty")
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: "/usr/bin/kitty" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: launched.append(list(command)) or object(),
    )

    assert tracker_sessions.close_launching_kitty_window() is True
    assert launched == [
        [
            "/usr/bin/kitty",
            "@",
            "--to",
            "unix:@source-kitty",
            "close-window",
            "--match",
            "id:73",
        ]
    ]


def test_spawn_terminal_falls_back_when_kitty_exits(monkeypatch):
    """Open the next emulator when Kitty quits before its window exists.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    launched = []
    placed = []
    dead = _TerminalProcess(111, 1, b"")
    dead.stderr = _Stderr(b"Failed to create GLFW temp window\n")
    live = _TerminalProcess(222, None)

    def which(name):
        """Return a path for the two emulators under test.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake path for Kitty or GNOME Terminal, otherwise None.
        """
        print(f"name={name}")
        if name in {"kitty", "gnome-terminal"}:
            print(f"/usr/bin/{name}")
            return f"/usr/bin/{name}"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Record one launcher argv and return its scripted process.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: the dead Kitty process, then the live GNOME Terminal process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        launched.append(list(command))
        process = dead if command[0] == "kitty" else live
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_terminal_placement",
        lambda pid, workspace=None, monitor=None, tile=None: placed.append(pid),
    )
    result = tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        title="Prompt refinement",
        kind="codex",
    )
    assert result == 0
    assert [item[0] for item in launched] == ["kitty", "gnome-terminal"]
    assert placed == [222]
    print(None)


def test_spawn_terminal_keeps_live_kitty(monkeypatch):
    """Keep Kitty when its process is still running after startup.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    launched = []

    def which(name):
        """Return a path for Kitty and GNOME Terminal.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake path for those emulators, otherwise None.
        """
        print(f"name={name}")
        if name in {"kitty", "gnome-terminal"}:
            print(f"/usr/bin/{name}")
            return f"/usr/bin/{name}"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Record the launcher and return a Kitty process that stays up.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: a live Kitty process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        launched.append(list(command))
        process = _TerminalProcess(333, None)
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(tracker_sessions, "schedule_terminal_placement", lambda *_a, **_k: None)
    result = tracker_sessions.spawn_terminal_with_command("exec tmux attach -t acc-codex-test")
    assert result == 0
    assert [item[0] for item in launched] == ["kitty"]
    print(None)


def test_spawn_terminal_reports_failure_when_every_foreground_terminal_exits(monkeypatch):
    """Report failure when every foreground terminal dies immediately.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators.

    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker_sessions._TERMINAL_STARTUP_GRACE_SECONDS = 0
    messages = []

    def which(name):
        """Return a path for Kitty only.

        Parameters: name - executable name requested by the launcher.

        Returns: a fake Kitty path, otherwise None.
        """
        print(f"name={name}")
        if name == "kitty":
            print("/usr/bin/kitty")
            return "/usr/bin/kitty"
        print(None)
        return None

    def popen(command, **_kwargs):
        """Return a Kitty process that has already exited.

        Parameters: command - terminal argv; _kwargs - ignored Popen options.

        Returns: an exited Kitty process.
        """
        print(f"command={command} _kwargs={_kwargs}")
        process = _TerminalProcess(444, 1)
        process.stderr = _Stderr(b"GLX: Failed to create context\n")
        print(process)
        return process

    monkeypatch.setattr(tracker_sessions.shutil, "which", which)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "")
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", popen)
    monkeypatch.setattr(tracker_sessions, "schedule_terminal_placement", lambda *_a, **_k: None)
    monkeypatch.setattr(tracker_sessions, "zenity_error", lambda message: messages.append(message))
    result = tracker_sessions.spawn_terminal_with_command("exec tmux attach -t acc-codex-test")
    assert result == 1
    assert messages
    print(None)


def test_spawn_terminal_survives_stderr_write_after_startup_grace(monkeypatch, tmp_path):
    """A foreground terminal writing to stderr after startup grace must not die with SIGPIPE/BrokenPipeError.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated temporary directory.
    Returns: None after verifying a real child survives post-grace stderr output and early exit still captures stderr.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setattr(tracker_sessions, "_TERMINAL_STARTUP_GRACE_SECONDS", 0.05)
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setattr(tracker_sessions, "schedule_terminal_placement", lambda *_a, **_k: None)
    monkeypatch.setattr(tracker_sessions, "zenity_error", lambda _message: None)
    monkeypatch.delenv("KBW_STARTUP_RESTORE", raising=False)

    marker = tmp_path / "survived.txt"
    kitty_script = tmp_path / "kitty"
    kitty_script.write_text(
        f"#!{sys.executable}\n"
        "import sys, time\n"
        "from pathlib import Path\n"
        "time.sleep(0.18)\n"
        "print('glfw_module=x11', file=sys.stderr, flush=True)\n"
        "print(None, file=sys.stderr, flush=True)\n"
        f"Path({str(marker)!r}).write_text('SURVIVED', encoding='utf-8')\n",
        encoding="utf-8",
    )
    kitty_script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: str(kitty_script) if name == "kitty" else None,
    )

    real_popen = subprocess.Popen
    spawned: list[subprocess.Popen] = []

    def tracking_popen(command, **kwargs):
        """Invoke real Popen and record the child process for exit verification.

        Parameters: command - executable argv; kwargs - subprocess.Popen options.
        Returns: the live subprocess.Popen handle.
        """
        print(f"command={command} kwargs={kwargs}", file=sys.stderr)
        proc = real_popen(command, **kwargs)
        spawned.append(proc)
        print(proc, file=sys.stderr)
        return proc

    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", tracking_popen)

    result = tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        title="Rust refactor",
        kind="codex",
    )
    assert result == 0
    assert len(spawned) == 1
    assert spawned[0].wait(timeout=5) == 0
    assert marker.read_text(encoding="utf-8") == "SURVIVED"

    # Peer check: an early-exiting foreground terminal still reports its real stderr and fails cleanly.
    kitty_script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "print('GLX: Failed to create context', file=sys.stderr, flush=True)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    kitty_script.chmod(0o755)
    failed = tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-test",
        title="Rust refactor",
        kind="codex",
    )
    assert failed == 1
    assert len(spawned) == 2
    assert spawned[1].wait(timeout=5) == 1
    print(None)


def test_spawn_terminal_startup_restore_rejects_exit_during_placement(monkeypatch):
    """Startup restore must not report success if a foreground terminal dies while waiting for placement.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None after verifying post-placement exit returns failure for hidden startup and falls back otherwise.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setattr(tracker_sessions, "_TERMINAL_STARTUP_GRACE_SECONDS", 0)
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "kitty-acc-agent-codex")
    monkeypatch.setenv("KBW_STARTUP_RESTORE", "1")

    class _LateExitProcess:
        """Fake terminal process that survives the grace check then exits before placement finishes.

        Parameters: none.
        Returns: None.
        """

        def __init__(self, pid: int) -> None:
            """Initialize the scripted late-exit process.

            Parameters: self - stand-in process; pid - fake process id.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} pid={pid}", file=sys.stderr)
            self.pid = pid
            self.polls = 0
            self.stderr = _Stderr(b"BrokenPipeError during startup\n")
            print(None, file=sys.stderr)

        def poll(self):
            """Stay alive on the initial grace poll, then report exit code 120.

            Parameters: self - stand-in process.
            Returns: None on the first poll, then 120.
            """
            print(f"self={object.__repr__(self)}", file=sys.stderr)
            self.polls += 1
            code = None if self.polls == 1 else 120
            print(code, file=sys.stderr)
            return code

    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name == "kitty" else None,
    )
    monkeypatch.setattr(
        tracker_sessions.subprocess,
        "Popen",
        lambda command, **_kwargs: _LateExitProcess(555),
    )
    monkeypatch.setattr(
        tracker_sessions,
        "place_terminal_process",
        lambda *_a, **_k: False,
    )

    result = tracker_sessions.spawn_terminal_with_command(
        "exec tmux attach -t acc-codex-6904dd8cabc4",
        title="ACC keyboard workflows to Rust",
        kind="codex",
        saved_monitor=2,
        hidden_startup_session_id="6904dd8cabc446c8a5ed4ab9fc5b1a06",
    )
    assert result == 1
    print(None)
