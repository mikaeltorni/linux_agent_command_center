"""test_agent_sessions checks: config_flags scenarios (split from tests/test_agent_sessions.py)."""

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


def test_sessions_enabled_respects_env(monkeypatch):
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS", raising=False)
    assert tracker_sessions.sessions_enabled() is False
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    assert tracker_sessions.sessions_enabled() is True


def test_restore_on_boot_disabled_by_default(monkeypatch):
    """Verify that an unset boot preference disables pane recovery.

    Parameters: monkeypatch - isolated boot preference.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", raising=False)
    assert tracker_sessions.restore_on_boot_enabled() is False
    print(None)


def test_restore_on_boot_honors_explicit_enable(monkeypatch):
    """Check that an explicit opt-in enables pane recovery.

    Parameters: monkeypatch - isolated boot preference.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "1")
    assert tracker_sessions.restore_on_boot_enabled() is True
    print(None)
