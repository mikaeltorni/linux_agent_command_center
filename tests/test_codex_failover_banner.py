"""test_codex_failover checks: banner scenarios (split from tests/test_codex_failover.py)."""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
import codex_failover
import tracker_sessions as sessions
from rate_limit_timer import terminal_banners_for_entries

from test_codex_failover_common import _codex_row, _running_inputs, _seed_target, state


def test_terminal_banner_shows_the_failover_target_suffix():
    """The top-left banner reads CX1→2 while a failover target is set.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entries = [
        {"note_id": "n1", "tmux_name": "acc-a", "kind": "codex", "codex_instance": "1"}
    ]
    banners = terminal_banners_for_entries(entries, status={}, failover_targets={"n1": 2})
    assert banners["n1"].prefix == "CX1→2"
    banners = terminal_banners_for_entries(entries, status={}, failover_targets={"n1": 1})
    assert banners["n1"].prefix == "CX1"
    banners = terminal_banners_for_entries(entries, status={})
    assert banners["n1"].prefix == "CX1"
    print(None)


def test_old_rotation_cannot_divert_a_blocked_taskbar_destination(state):
    """Wait for the selected tile even if an old console allowed rotation.

    Parameters: state - isolated registry.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state)
    with sessions.locked_registry(state) as registry:
        registry["sessions"][row["id"]].update(codex_failover_target=2, codex_failover_forever=True)
    accounts = [
        dict(id=i, authenticated=True, available=True, failover_target=2 if i == 1 else None,
             windows=[dict(label="5h", used_percent=used, resets_at=2000)])
        for i, used in ((1, 100), (2, 100), (3, 10))
    ]
    before = sessions.list_sessions(root=state)
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    run = lambda: codex_failover.auto_failover_once(
        before, quota=quota, root=state, now=1000, tmux_has_session=lambda _: True,
        retarget_fn=lambda *_: 0,
    )
    assert run() == []
    accounts[1]["windows"][0]["used_percent"] = 20
    assert run() == [dict(session_id=row["id"], from_instance=1, to_instance=2, status=0)]
    assert sessions.list_sessions(root=state) == before
    print(None)


def test_terminal_banner_shows_forever_marker():
    """The banner reads CX1→2∞ while forever-cycling failover is on.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entries = [
        {"note_id": "n1", "tmux_name": "acc-a", "kind": "codex", "codex_instance": "1"}
    ]
    banners = terminal_banners_for_entries(
        entries, status={}, failover_targets={"n1": 2}, failover_forever={"n1": True}
    )
    assert banners["n1"].prefix == "CX1→2∞"
    banners = terminal_banners_for_entries(entries, status={}, failover_forever={"n1": True})
    assert banners["n1"].prefix == "CX1∞"
    banners = terminal_banners_for_entries(
        entries, status={}, failover_targets={"n1": 2}
    )
    assert banners["n1"].prefix == "CX1→2"
    print(None)
