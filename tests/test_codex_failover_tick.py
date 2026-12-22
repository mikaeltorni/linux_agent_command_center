"""test_codex_failover checks: tick scenarios (split from tests/test_codex_failover.py)."""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import codex_failover
import tracker_sessions as sessions
from kitty_outline_helper import BannerSpec, TerminalBannerHost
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


@pytest.mark.parametrize("check", ["badge", "autoswap"])
def test_status_tick_uses_the_bar_schedule_after_a_native_handoff(state, monkeypatch, check):
    """Keep the rendered badge and the next switch on the receiving account's schedule.

    Parameters: state - isolated registry; monkeypatch - native retarget fixture;
        check - which public surface to assert after the CX1 to CX2 handoff.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} check={check}")
    from agent_status_publisher import publish_agent_status_tick
    from codex_account_instances import run_instance_command

    assert run_instance_command(["priority", "1"]) == 0
    row = _codex_row(state, note_id="cx-handoff")
    assert _seed_target(row["id"], 2, root=state)
    accounts = [
        {
            "id": account,
            "failover_target": target,
            "available": True,
            "authenticated": True,
            "windows": [{"label": "5h", "used_percent": used, "resets_at": deadline}],
        }
        for account, target, used, deadline in ((1, 2, 100, 2000), (2, 3, 10, 3000), (3, 1, 90, 8000))
    ]
    quota = {"clis": {"codex": {"enabled": True, "selected": 1, "instances": accounts}}}
    def retarget_pane(session_id, target):
        """Simulate the native retarget's persisted account pin.

        Parameters: session_id - source registry id; target - receiving account.
        Returns: successful exit status.
        """
        print(f"session_id={session_id} target={target}")
        with sessions.locked_registry(state) as registry:
            registry["sessions"][session_id]["launch_env"]["ACC_CODEX_INSTANCE"] = str(target)
        print(0)
        return 0

    retarget = MagicMock(side_effect=retarget_pane)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    syncer = MagicMock()
    options = dict(
        state_dir=state, capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        outline_sync=syncer, activity_state={}, rate_limit_status=quota, harness_rates=[],
    )
    publish_agent_status_tick(
        *_running_inputs(sessions.list_sessions(root=state)),
        now=datetime.fromtimestamp(1000, timezone.utc), **options,
    )
    retarget.assert_called_once_with(row["id"], 2)

    retarget.reset_mock()
    if check == "badge":
        publish_agent_status_tick(
            *_running_inputs(sessions.list_sessions(root=state)),
            now=datetime.fromtimestamp(1001, timezone.utc), **options,
        )
        banner = syncer.sync.call_args.kwargs["rate_limit_timers"]["cx-handoff"]
        spec = BannerSpec(banner.prefix, banner.deadline, banner.rgb, fallback=banner.fallback)
        assert spec.text(now=1001) == "CX2→3"
        retarget.assert_not_called()
    else:
        # CX1 has recovered by the time CX2 hits its limit. CX3 is scheduled
        # by the bar, so it remains the next destination even with CX1 ready.
        accounts[0]["windows"][0].update(used_percent=0, resets_at=8100)
        accounts[1]["windows"][0].update(used_percent=100, resets_at=7000)
        accounts[2]["windows"][0]["used_percent"] = 100
        publish_agent_status_tick(
            *_running_inputs(sessions.list_sessions(root=state)),
            now=datetime.fromtimestamp(2200, timezone.utc), **options,
        )
        retarget.assert_not_called()
        accounts[2]["windows"][0]["used_percent"] = 90
        publish_agent_status_tick(
            *_running_inputs(sessions.list_sessions(root=state)),
            now=datetime.fromtimestamp(2201, timezone.utc), **options,
        )
        retarget.assert_called_once_with(row["id"], 3)
        publish_agent_status_tick(
            *_running_inputs(sessions.list_sessions(root=state)),
            now=datetime.fromtimestamp(2202, timezone.utc), **options,
        )
        banner = syncer.sync.call_args.kwargs["rate_limit_timers"]["cx-handoff"]
        spec = BannerSpec(banner.prefix, banner.deadline, banner.rgb, fallback=banner.fallback)
        assert spec.text(now=2202) == "CX3→1"
        retarget.assert_called_once_with(row["id"], 3)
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


@pytest.mark.parametrize("quota_case", ["rate-limit", "weekly-floor", "single-account"])
def test_cx3_status_tick_requires_live_source_and_opt_in(state, monkeypatch, quota_case):
    """Only live opted-in consoles on the affected account may switch.

    Parameters: state - isolated tracker root; monkeypatch - external boundary patches;
        quota_case - native exhaustion, weekly floor or legacy single-account reading.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} quota_case={quota_case}")
    from agent_status_publisher import publish_agent_status_tick
    from codex_account_instances import create_instance, run_instance_command, select_instance

    for _ in range(2):
        create_instance(open_login=False)
    assert run_instance_command(["priority", "1"]) == 0
    select_instance(3)
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "5" if quota_case == "weekly-floor" else "0")
    opted_in = _codex_row(state, instance=3, tmux_name="acc-on")
    opted_out = _codex_row(state, instance=3, tmux_name="acc-off")
    healthy = _codex_row(state, instance=2, tmux_name="acc-healthy")
    closed = _codex_row(state, instance=3, tmux_name="acc-closed")
    unknown = _codex_row(state, instance="", tmux_name="acc-unknown")
    legacy = _codex_row(state, instance="", tmux_name="acc-legacy")
    rows = (opted_in, opted_out, healthy, closed, unknown, legacy)
    with sessions.locked_registry(state) as registry:
        stored = registry["sessions"]
        stored[legacy["id"]]["launch_env"] = {"CODEX_HOME": str(state / ".codex-account-3")}
        for row in rows:
            if row != opted_out:
                if quota_case == "single-account":
                    stored[row["id"]]["cli_failover_target"] = "VB1"
                else:
                    stored[row["id"]]["codex_failover_target"] = 1
    live = {row["tmux_name"] for row in rows if row != closed}
    reference = time.time()
    accounts = [
        {"id": account, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 100 if account == 3 and quota_case != "weekly-floor" else 10,
             "resets_at": reference + 3600},
            {"label": "week", "used_percent": ({"weekly-floor": 95, "single-account": 100}.get(quota_case, 10)
                                                if account == 3 else 10),
             "resets_at": reference + 86400},
        ]} for account in (1, 2, 3)
    ]
    codex = ({"enabled": True, "selected": 3, "instances": accounts}
             if quota_case != "single-account" else {"enabled": True, "selected": 3, **accounts[2]})
    vibe = {"enabled": True, "available": True, "authenticated": True}
    transfer = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_transfer_to_cli", transfer)
    retarget = MagicMock(return_value=0)
    syncer = MagicMock()
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    before = sessions.list_sessions(root=state)
    publish_agent_status_tick(
        *_running_inputs(before), now=datetime.fromtimestamp(reference, timezone.utc),
        state_dir=state, capture_pane=lambda _: "› \n", tmux_has_session=live.__contains__,
        outline_sync=syncer, activity_state={}, rate_limit_status={"clis": {"codex": codex, "vibe": vibe}}, harness_rates=[],
    )
    selected = sorted([opted_in["id"], legacy["id"]])
    if quota_case == "single-account":
        retarget.assert_not_called()
        assert sorted(call.args for call in transfer.call_args_list) == [
            (session_id, "vibe", 1, state) for session_id in selected
        ]
    else:
        transfer.assert_not_called()
        assert sorted(call.args for call in retarget.call_args_list) == [
            (session_id, 1) for session_id in selected
        ]
    assert sessions.list_sessions(root=state) == before
    if quota_case == "rate-limit":
        banner = syncer.sync.call_args.kwargs["rate_limit_timers"]["acc-off"]
        assert BannerSpec(banner.prefix, banner.deadline, banner.rgb, fallback=banner.fallback).display_prefix == "CX3"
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
