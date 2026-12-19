"""test_agent_sessions checks: installer scenarios (split from tests/test_agent_sessions.py)."""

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


def test_installer_registers_default_on_agent_sessions_component():
    components = (ROOT / "installer" / "components.sh").read_text(encoding="utf-8")
    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"agent_sessions|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "agent_sessions"
    assert fields[2] == "on"
    assert fields[3] == "configure_agent_sessions"


def test_installer_wires_super_s_hotkey():
    source = (ROOT / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert "<Super>s" in source
    assert "custom-keybindings" in source
    assert "acc-agent-sessions" in source
    assert "acc-session-worktrees" in source
    assert "sessions worktrees --gui" in source
    assert "AGENT_COMMAND_CENTER_SESSIONS=1" in source
    assert "/bin/bash" in source
    assert "acc_sessions_ensure_gui_env" in source
