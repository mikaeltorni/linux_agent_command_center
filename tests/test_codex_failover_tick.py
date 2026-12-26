"""test_codex_failover checks: tick scenarios (split from tests/test_codex_failover.py)."""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import codex_failover
import tracker_sessions as sessions
from rate_limit_timer import terminal_banners_for_entries

from test_codex_failover_common import _codex_row, _running_inputs, _seed_target, state


def test_status_tick_fails_over_after_cx2_recovers_with_saved_cx1_self_target(state, monkeypatch):
    """Run automatic priority failover when the saved target matches the blocked source.

    Parameters: state - isolated tracker registry; monkeypatch - fixture for the pane retarget boundary.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from agent_status_publisher import publish_agent_status_tick
    from codex_account_instances import run_instance_command

    assert run_instance_command(["priority", "1"]) == 0
    row = _codex_row(state)
    assert _seed_target(row["id"], 1, root=state)
    accounts = [
        {
            "id": account,
            "available": True,
            "authenticated": True,
            "windows": [{"label": "5h", "used_percent": 100, "resets_at": deadline}],
        }
        for account, deadline in ((1, 2000), (2, 1000))
    ]
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    retarget = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    options = dict(
        state_dir=state, capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        apply_outlines=False, activity_state={}, rate_limit_status=quota, harness_rates=[],
    )
    publish_agent_status_tick(
        *_running_inputs(sessions.list_sessions(root=state)),
        now=datetime.fromtimestamp(999, timezone.utc), **options,
    )
    retarget.assert_not_called()
    accounts[1]["windows"][0].update(used_percent=0, resets_at=19000)
    publish_agent_status_tick(
        *_running_inputs(sessions.list_sessions(root=state)),
        now=datetime.fromtimestamp(1001, timezone.utc), **options,
    )
    retarget.assert_called_once_with(row["id"], 2)
    print(None)


def test_instance_blocked_reads_the_accounts_own_poller_window():
    """Only the exhausted instance counts as blocked, not its sibling.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = time.time()
    status = {
        "clis": {
            "codex": {
                "enabled": True,
                "instances": [
                    {
                        "id": 1,
                        "windows": [
                            {"label": "5h", "resets_at": now + 3600, "used_percent": 100}
                        ],
                    },
                    {
                        "id": 2,
                        "windows": [
                            {"label": "5h", "resets_at": now + 3600, "used_percent": 40}
                        ],
                    },
                ],
            }
        }
    }
    assert codex_failover.instance_blocked(1, status, now=now) is True
    assert codex_failover.instance_blocked(2, status, now=now) is False
    print(None)


def test_cx3_status_tick_checks_actual_tmux_account(state, monkeypatch):
    """Check the account of the live process when the registry claims CX3.

    Parameters: state - isolated registry and tmux socket; monkeypatch - environment and retarget patches.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from shutil import copy2
    from subprocess import run

    from agent_status_publisher import publish_agent_status_tick

    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", str(state))
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "0")
    native = copy2("/bin/sleep", state / "codex-native")
    running = _codex_row(state, instance=3, tmux_name="acc-cx3-running")
    mismatched = _codex_row(state, instance=3, tmux_name="acc-cx3-metadata-only")
    similar_name = _codex_row(state, instance=3, tmux_name="acc-cx3")
    for row in (running, mismatched, similar_name):
        assert _seed_target(row["id"], 1, root=state)
    try:
        for row, live_account in ((running, 3), (mismatched, 2)):
            run(["tmux", "new-session", "-d", "-s", row["tmux_name"],
                 "-e", f"ACC_CODEX_INSTANCE={live_account}", native, "30"], check=True, timeout=5)
        reference = time.time()
        quota = {"clis": {"codex": {"enabled": True, "instances": [
            {"id": account, "authenticated": True, "available": True, "windows": [
                {"label": "5h", "used_percent": used, "resets_at": reference + 3600},
            ]} for account, used in ((1, 0), (2, 0), (3, 100))
        ]}}}
        retarget = MagicMock(return_value=0)
        monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
        publish_agent_status_tick(
            *_running_inputs(sessions.list_sessions(root=state)),
            now=datetime.fromtimestamp(reference, timezone.utc), state_dir=state,
            apply_outlines=False, activity_state={}, rate_limit_status=quota, harness_rates=[],
        )
        retarget.assert_called_once_with(running["id"], 1)
    finally:
        run(["tmux", "kill-server"], check=False, timeout=5)
    print(None)


def test_auto_failover_retargets_only_blocked_live_sessions(state):
    """Only retarget a live blocked source with a verified destination.

    Parameters: state - isolated tracker registry.
    Returns: None.
    """
    print(f"state={state}")
    blocked = _codex_row(state, instance=1, tmux_name="acc-a")
    _codex_row(state, instance=2, tmux_name="acc-healthy")
    _codex_row(state, instance=3, tmux_name="acc-self")
    _codex_row(state, instance=1, tmux_name="acc-dead")
    sessions.record_session(
        kind="grok", project_path=str(state), project_name="test", summary="grok",
        tmux_name="acc-g", root=state,
    )
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        dict(id=i, available=True, authenticated=True, failover_target=target,
             windows=[dict(label="5h", used_percent=used, resets_at=2000)])
        for i, target, used in ((1, 2, 100), (2, 1, 10), (3, 3, 100))
    ]}}}
    retarget = MagicMock(return_value=0)
    rows = sessions.list_sessions(root=state)
    options = dict(tmux_has_session=lambda name: name != "acc-dead", retarget_fn=retarget, now=1000)
    assert codex_failover.auto_failover_once(rows, quota={}, **options) == []
    assert codex_failover.auto_failover_once(rows, quota=quota, **options) == [
        dict(session_id=blocked["id"], from_instance=1, to_instance=2, status=0),
    ]
    retarget.assert_called_once_with(blocked["id"], 2)
    print(None)


@pytest.mark.parametrize("used,early,target", [(97, True, 1), (100, False, 1), (100, True, "VB1")])
def test_tick_switches_only_running_cx2_turns(state, monkeypatch, used, early, target):
    """Keep inactive CX2 peers in place across early, exhaustion and provider switches.

    Parameters: state - isolated registry; monkeypatch - external boundary patches;
        used - five-hour usage; early - tile trigger; target - scheduled account or CLI.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} used={used} early={early} target={target}")
    from agent_status_publisher import publish_agent_status_tick

    panes = {
        "acc-working": "• Working (32s • esc to interrupt)",
        "acc-idle": "› Ask Codex to do anything",
        "acc-done": "─ Worked for 3m ─\n› ",
        "acc-draft": "› unsent draft",
        "acc-stopped": "■ Conversation interrupted - tell the model what to do differently.\n› ",
        "acc-missing": None,
    }
    rows = [_codex_row(state, instance=2, tmux_name=name) for name in panes]
    before = sessions.list_sessions(root=state)
    quota = {"clis": {
        "codex": {"enabled": True, "instances": [
            dict(id=1, available=True, authenticated=True, windows=[
                dict(label="5h", used_percent=43, resets_at=3000)]),
            dict(id=2, available=True, authenticated=True, failover_target=target,
                 failover_on_5h=early, windows=[dict(label="5h", used_percent=used, resets_at=3000)]),
        ]},
        "vibe": dict(enabled=True, available=True, authenticated=True),
    }}
    native, transfer = MagicMock(return_value=0), MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_default_retarget", native)
    monkeypatch.setattr(codex_failover, "_transfer_to_cli", transfer)
    publish_agent_status_tick(
        *_running_inputs(rows, active={"acc-working"}),
        now=datetime.fromtimestamp(1000, timezone.utc), state_dir=state,
        capture_pane=panes.get, tmux_has_session=lambda _: True, apply_outlines=False,
        activity_state={}, rate_limit_status=quota, harness_rates=[],
    )
    if target == 1:
        native.assert_called_once_with(rows[0]["id"], 1)
        transfer.assert_not_called()
    else:
        transfer.assert_called_once_with(rows[0]["id"], "vibe", 1, state)
        native.assert_not_called()
    assert sessions.list_sessions(root=state) == before
    print(None)


def test_protected_5h_target_redirects_to_available_peer(state):
    """Redirect automatically when a scheduled Codex target hits its 5h failover limit.

    Parameters: state - isolated registry root.
    Returns: None.
    """
    print(f"state={state}")
    row_cx1 = _codex_row(state, instance=1, tmux_name="acc-cx1", note_id="note-cx1")
    row_cx3 = _codex_row(state, instance=3, tmux_name="acc-cx3", note_id="note-cx3")
    # CX1 -> CX2 and CX3 -> CX2 while CX2 is at 97% used with failover_on_5h=True.
    accounts = [
        dict(id=1, available=True, authenticated=True, failover_target=2, failover_on_5h=False,
             windows=[dict(label="5h", used_percent=100, resets_at=2000)]),
        dict(id=2, available=True, authenticated=True, failover_target=1, failover_on_5h=True,
             windows=[dict(label="5h", used_percent=97, resets_at=2000)]),
        dict(id=3, available=True, authenticated=True, failover_target=2, failover_on_5h=False,
             windows=[dict(label="5h", used_percent=40, resets_at=2000)]),
    ]
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    move = MagicMock(return_value=0)
    result = codex_failover.auto_failover_once(
        [row_cx1], quota=quota, now=1000, root=state,
        tmux_has_session=lambda name: True, retarget_fn=move,
    )
    assert result == [dict(session_id=row_cx1["id"], from_instance=1, to_instance=3, status=0)]
    move.assert_called_once_with(row_cx1["id"], 3)
    assert codex_failover.failover_targets_by_outline_id([row_cx1], status=quota, now=1000) == {"note-cx1": 3}

    # CX3 exhausted targeting 5h-limited CX2 redirects to available CX1.
    accounts[0]["windows"][0]["used_percent"] = 40
    accounts[2]["windows"][0]["used_percent"] = 100
    move.reset_mock()
    result_cx3 = codex_failover.auto_failover_once(
        [row_cx3], quota=quota, now=1000, root=state,
        tmux_has_session=lambda name: True, retarget_fn=move,
    )
    assert result_cx3 == [dict(session_id=row_cx3["id"], from_instance=3, to_instance=1, status=0)]
    move.assert_called_once_with(row_cx3["id"], 1)

    # Priority preference chooses the preferred peer (CX4 over CX3) when both are available.
    accounts[0]["windows"][0]["used_percent"] = 100
    accounts[2]["windows"][0]["used_percent"] = 40
    accounts.append(
        dict(id=4, available=True, authenticated=True, failover_target=0, failover_on_5h=False,
             windows=[dict(label="5h", used_percent=40, resets_at=2000)])
    )
    (state / "codex-priority").write_text("4\n", encoding="utf-8")
    move.reset_mock()
    result_prio = codex_failover.auto_failover_once(
        [row_cx1], quota=quota, now=1000, root=state,
        tmux_has_session=lambda name: True, retarget_fn=move,
    )
    assert result_prio == [dict(session_id=row_cx1["id"], from_instance=1, to_instance=4, status=0)]

    # When no peer is available (all peers 5h-limited or blocked), do not redirect.
    accounts[2]["failover_on_5h"] = True
    accounts[2]["windows"][0]["used_percent"] = 96
    accounts[3]["windows"][0]["used_percent"] = 100
    move.reset_mock()
    assert codex_failover.auto_failover_once(
        [row_cx1], quota=quota, now=1000, root=state,
        tmux_has_session=lambda name: True, retarget_fn=move,
    ) == []
    move.assert_not_called()
    assert codex_failover.failover_targets_by_outline_id([row_cx1], status=quota, now=1000) == {}
    print(None)
