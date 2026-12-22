#!/usr/bin/env python3
"""Shared helpers, fixtures, and constants for the test_agent_sessions test modules.

Split out of tests/test_agent_sessions.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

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

ROOT = Path(__file__).resolve().parent.parent


TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


SCRATCH = Path("/tmp/grok-goal-692d68001551/implementer")


def load_tracker_module():
    """Import the executable tracker script for direct helper testing."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_sessions", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_sessions", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _raw_launch_outcome(monkeypatch, kind: str, argv: list[str]) -> dict:
    """Run ``raw-launch`` and report whether it wrapped or executed directly.

    Parameters: monkeypatch - pytest patcher; kind - ACC agent kind; argv -
        native arguments after the executable.
    Returns: ``{"route": "direct"|"wrapped", "command": [...], "env": {...}}``.
    """
    print(f"monkeypatch={monkeypatch} kind={kind} argv={argv}")
    tracker = load_tracker_module()
    outcome: dict = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})

    def fake_wrap(_kind, _path, env, command):
        """Record a tracked tmux/terminal launch.

        Parameters: _kind - agent kind; _path - project; env - launch env;
            command - native argv.
        Returns: None; exits like the real exec.
        """
        print(f"command={command}")
        outcome.update(route="wrapped", command=command, env=env)
        raise SystemExit(0)

    def fake_execvpe(_executable, command, env):
        """Record a direct native exec.

        Parameters: _executable - program; command - argv; env - environment.
        Returns: None; exits like the real exec.
        """
        print(f"command={command}")
        outcome.update(route="direct", command=command, env=env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "exec_agent_command", fake_wrap)
    monkeypatch.setattr(tracker.os, "execvpe", fake_execvpe)
    executable = f"/home/test/.local/bin/{kind}"
    with pytest.raises(SystemExit):
        tracker.cmd_raw_launch(argparse.Namespace(kind=kind, command=["--", executable, *argv]))
    print(outcome)
    return outcome


def _stub_wrapped_terminal(monkeypatch):
    """Simulate tmux creation and both terminal routes without touching the desktop.

    Parameters: monkeypatch - pytest patcher for launch collaborators.
    Returns: list collecting simulated tmux session names.
    """
    print(f"monkeypatch={monkeypatch}")
    launched = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in launched)
    monkeypatch.setattr(
        tracker_sessions, "create_tmux_agent_session",
        lambda name, path, argv: launched.append(name) or 0,
    )
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", lambda *args: None)
    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker_sessions, "attach_session_in_new_terminal", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker_sessions, "close_launching_kitty_window", lambda: False)
    print(launched)
    return launched


def _stub_spawn_placement(monkeypatch, placement, desktop="1"):
    """Route ``spawn_terminal_with_command`` placement calls into a capture list.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators;
        placement - placement returned for the ``/repo`` project path;
        desktop - mocked active X11 desktop output.

    Returns: the list collecting ``(pid, workspace, monitor, tile)`` requests.
    """
    print(f"monkeypatch={monkeypatch} placement={placement} desktop={desktop}")
    placed: list[tuple[int, int | None, int | None, str | None]] = []

    class Process:
        pid = 731

    monkeypatch.setattr(
        tracker_sessions.subprocess, "run",
        lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 0, desktop, ""),
    )
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(tracker_sessions, "ensure_provider_window_icon", lambda _kind: "")
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"kitty", "xdotool"} else None,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "resolve_project_placement",
        lambda project_path, **_kwargs: (
            placement if project_path == "/repo" else ProjectPlacement()
        ),
    )
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_terminal_placement",
        lambda pid, workspace=None, monitor=None, tile=None: placed.append(
            (pid, workspace, monitor, tile)
        ),
    )
    monkeypatch.setattr(tracker_sessions.subprocess, "Popen", lambda *_a, **_k: Process())
    print(placed)
    return placed


def _stub_inplace_placement(monkeypatch, placement, desktop="1"):
    """Route in-place window placement calls into a capture list.

    Parameters: monkeypatch - pytest fixture that replaces launch collaborators;
        placement - placement returned for the ``/repo`` project path;
        desktop - mocked active X11 desktop output.

    Returns: the list collecting ``(window_id, workspace, monitor, tile)`` requests.
    """
    print(f"monkeypatch={monkeypatch} placement={placement} desktop={desktop}")
    placed: list[tuple[str, int | None, int | None, str | None]] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        tracker_sessions.subprocess, "run",
        lambda argv, **_kwargs: subprocess.CompletedProcess(argv, 0, desktop, ""),
    )

    monkeypatch.setattr(
        tracker_sessions,
        "resolve_project_placement",
        lambda project_path, **_kwargs: (
            placement if project_path == "/repo" else ProjectPlacement()
        ),
    )
    monkeypatch.setattr(tracker_sessions, "current_window_id", lambda: "0x4000012")
    monkeypatch.setattr(
        tracker_sessions,
        "schedule_window_placement",
        lambda window_id, workspace=None, monitor=None, tile=None: placed.append(
            (window_id, workspace, monitor, tile)
        ),
    )
    print(placed)
    return placed


class _TerminalProcess:
    """Stand in for a spawned terminal process.

    Parameters: none. The constructor records the process id, exit poll, and
        stderr bytes used by spawn tests.

    Returns: None.
    """

    def __init__(self, pid, exit_code, stderr=b""):
        """Store the fake process outcome.

        Parameters: self - the process stand-in; pid - reported process id;
            exit_code - poll result, or None while the process stays up;
            stderr - bytes the failed launcher would have written.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} pid={pid} exit_code={exit_code} stderr={stderr}")
        self.pid = pid
        self.exit_code = exit_code
        self.stderr = stderr if isinstance(stderr, bytes) else stderr
        print(None)

    def poll(self):
        """Return the stored exit code.

        Parameters: self - the process stand-in.

        Returns: the exit code, or None when the process is still running.
        """
        print(f"self={object.__repr__(self)}")
        print(self.exit_code)
        return self.exit_code

    def read(self):
        """Return the stored stderr bytes.

        Parameters: self - unused; this method is not used on the process.

        Returns: empty bytes.
        """
        print(f"self={object.__repr__(self)}")
        print(b"")
        return b""


class _Stderr:
    """Readable stderr stand-in for a failed terminal launch.

    Parameters: none.

    Returns: None.
    """

    def __init__(self, payload):
        """Store stderr bytes.

        Parameters: self - the stderr stand-in; payload - bytes to return.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} payload={payload}")
        self.payload = payload
        print(None)

    def read(self):
        """Return the stored stderr bytes.

        Parameters: self - the stderr stand-in.

        Returns: the stored payload.
        """
        print(f"self={object.__repr__(self)}")
        print(self.payload)
        return self.payload
