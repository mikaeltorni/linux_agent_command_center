"""Shared helpers, fixtures, and constants for the test_codex_failover test modules.

Split out of tests/test_codex_failover.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import codex_failover
import tracker_sessions as sessions
from kitty_outline_helper import BannerSpec, TerminalBannerHost
from rate_limit_timer import terminal_banners_for_entries

@pytest.fixture
def state(tmp_path, monkeypatch):
    """Point the tracker state root and HOME at one isolated directory.

    Parameters: tmp_path - pytest temp dir; monkeypatch - env fixture.
    Returns: the isolated state root Path.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    print(tmp_path)
    return tmp_path


def _codex_row(state, instance="1", note_id="", tmux_name="acc-failover-test"):
    """Record one codex session registry row pinned to one instance.

    Parameters: state - state root; instance - ACC_CODEX_INSTANCE pin;
        note_id - optional in-progress note id; tmux_name - tmux session name.
    Returns: the registry row dict.
    """
    print(f"state={state} instance={instance} note_id={note_id} tmux_name={tmux_name}")
    launch_env = {"ACC_CODEX_INSTANCE": str(instance)}
    if note_id:
        launch_env["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"] = note_id
    row = sessions.record_session(
        kind="codex",
        project_path=str(state),
        project_name="test",
        summary="failover row",
        tmux_name=tmux_name,
        launch_env=launch_env,
        root=state,
    )
    print(row)
    return row


def _seed_target(session_id, target, *, root):
    """Seed the registry format used by the taskbar on older installations.

    Parameters: session_id - isolated session id; target - account or zero for legacy Off;
        root - temporary tracker state directory.
    Returns: the seeded row.
    """
    print(f"session_id={session_id} target={target} root={root}")
    with sessions.locked_registry(root) as registry:
        row = registry["sessions"][session_id]
        if target:
            row["codex_failover_target"] = target
        else:
            row["codex_failover_off"] = True
    print(row)
    return row


def _running_inputs(rows, *, active=None):
    """Supply current tracker turns by launch feature key without changing the registry.

    Parameters: rows - isolated session records; active - running tmux names, default all.
    Returns: the tracker and session inputs to a status tick.
    """
    print(f"rows={object.__repr__(rows)} active={active}")
    agents = {}
    registered = []
    for row in rows:
        key = row["id"]
        env = {**row["launch_env"], "CODEX_AGENT_FEATURE_KEY": key}
        registered.append({**row, "launch_env": env})
        if active is None or row["tmux_name"] in active:
            agents[key] = dict(token=key, kind=row["kind"], feature_key=key,
                               active_turn=True, active_turn_id=key)
    result = ({"agents": agents}, registered)
    print(result[0], object.__repr__(registered))
    return result
