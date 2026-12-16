"""Click-driven CX failover: banner clicks cycle, persist, and auto-retarget."""

import ctypes as C
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import codex_failover
import tracker_sessions as sessions
from kitty_outline import OutlineFrameController, build_frame_clickable_line
from kitty_outline_helper import BannerSpec, OutlineHelperApp, TerminalBannerHost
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


def test_next_failover_target_cycles_instances_then_off():
    """Clicks walk the other instances in order and finally switch off.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert codex_failover.next_failover_target(0, 1, [1, 2, 3]) == 2
    assert codex_failover.next_failover_target(2, 1, [1, 2, 3]) == 3
    assert codex_failover.next_failover_target(3, 1, [1, 2, 3]) == 0
    assert codex_failover.next_failover_target(0, 1, [1, 2]) == 2
    assert codex_failover.next_failover_target(2, 1, [1, 2]) == 0
    # A session already on the target falls back to the first other instance.
    assert codex_failover.next_failover_target(2, 2, [1, 2, 3]) == 1
    # A single registered instance leaves no failover choice.
    assert codex_failover.next_failover_target(0, 1, [1]) == 0
    print(None)


def test_record_and_consume_outline_clicks_roundtrip(state):
    """Clicks are journalled, consumed once, and the journal is cleared.

    Parameters: state - isolated state root fixture.
    Returns: None.
    """
    print(f"state={state}")
    assert codex_failover.record_outline_click("note-1", state) is True
    assert codex_failover.record_outline_click("acc-other", state) is True
    assert codex_failover.record_outline_click("", state) is False

    pending = codex_failover.read_pending_clicks(state)
    assert [record["note_id"] for record in pending] == ["note-1", "acc-other"]

    consumed = codex_failover.consume_outline_clicks(state)
    assert consumed == pending
    assert codex_failover.consume_outline_clicks(state) == []
    print(None)


def test_cycle_session_failover_persists_in_registry(state):
    """Each cycle stores the next target in the on-disk session row.

    Parameters: state - isolated state root fixture.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance="1")
    assert codex_failover.cycle_session_failover(
        row["id"], instance_ids=[1, 2, 3], root=state
    ) == 2
    stored = sessions.get_session(row["id"], root=state)
    assert stored["codex_failover_target"] == 2
    assert codex_failover.cycle_session_failover(
        row["id"], instance_ids=[1, 2, 3], root=state
    ) == 3
    assert codex_failover.cycle_session_failover(
        row["id"], instance_ids=[1, 2, 3], root=state
    ) == 0
    stored = sessions.get_session(row["id"], root=state)
    assert "codex_failover_target" not in stored
    print(None)


def test_process_outline_clicks_cycles_the_clicked_session(state):
    """A banner click on the note id cycles that session's failover target.

    Parameters: state - isolated state root fixture.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance="1", note_id="note-9")
    rows = sessions.list_sessions(root=state)
    codex_failover.record_outline_click("note-9", state)
    changes = codex_failover.process_outline_clicks(
        state, rows, root=state, instance_ids=[1, 2, 3]
    )
    assert changes == [
        {"session_id": row["id"], "outline_id": "note-9", "target": 2}
    ]
    assert sessions.get_session(row["id"], root=state)["codex_failover_target"] == 2

    # Unknown outline ids are ignored and still consumed.
    codex_failover.record_outline_click("note-unknown", state)
    assert codex_failover.process_outline_clicks(
        state, rows, root=state, instance_ids=[1, 2, 3]
    ) == []
    print(None)


def test_status_tick_publishes_each_click_before_automatic_failover(state, monkeypatch):
    """Publish both CX2 labels immediately and honor off on a blocked account.

    Parameters: state - isolated tracker registry; monkeypatch - patches external services.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from agent_status_publisher import publish_agent_status_tick

    note_id = "note-cx2"
    row = _codex_row(state, instance="2", note_id=note_id)
    session_id = row["id"]
    codex_failover.set_session_failover_target(session_id, 1, root=state)
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {"CX1": ("codex", 1), "CX2": ("codex", 2)})
    blocked = MagicMock(return_value=True)
    retarget = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "instance_blocked", blocked)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    sync = MagicMock()

    for expected_label, expected_target, account_blocked in (("CX2", 0, True), ("CX2→1", 1, False)):
        blocked.return_value = account_blocked
        assert codex_failover.record_outline_click(note_id, state)
        publish_agent_status_tick(
            {"agents": {}}, sessions.list_sessions(root=state), state_dir=state,
            capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
            outline_sync=sync, activity_state={}, rate_limit_status={}, harness_rates=[],
        )
        assert codex_failover.session_failover_target(sessions.get_session(session_id, root=state)) == expected_target
        retarget.assert_not_called()
        assert sync.sync.call_args.kwargs["rate_limit_timers"][note_id].prefix == expected_label
        assert note_id in sync.sync.call_args.kwargs["clickable_labels"]

    blocked.return_value = True
    stale_rows = sessions.list_sessions(root=state)
    # The helper can turn failover off after the tracker has read its rows.
    assert codex_failover.cycle_outline_failover(note_id, 2) == 0
    publish_agent_status_tick(
        {"agents": {}}, stale_rows, state_dir=state,
        capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        outline_sync=sync, activity_state={}, rate_limit_status={}, harness_rates=[],
    )
    retarget.assert_not_called()
    print(None)


def test_failover_map_and_clickable_ids(state):
    """Only Codex sessions with a real choice become clickable / suffixed.

    Parameters: state - isolated state root fixture.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance="1", note_id="note-1")
    other = sessions.record_session(
        kind="grok",
        project_path=str(state),
        project_name="test",
        summary="grok row",
        tmux_name="acc-grok-test",
        root=state,
    )
    codex_failover.set_session_failover_target(row["id"], 2, root=state)
    rows = sessions.list_sessions(root=state)

    targets = codex_failover.failover_targets_by_outline_id(rows)
    assert targets == {"note-1": 2}

    assert codex_failover.clickable_outline_ids(rows, instance_ids=[1, 2]) == {"note-1"}
    assert codex_failover.clickable_outline_ids(rows, instance_ids=[1]) == set()
    # Preserve the reached destination for priority fallback without a self arrow.
    codex_failover.set_session_failover_target(row["id"], 1, root=state)
    fresh_rows = sessions.list_sessions(root=state)
    assert codex_failover.failover_targets_by_outline_id(fresh_rows) == {"note-1": 1}
    assert other["kind"] == "grok"
    print(None)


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
    assert codex_failover.set_session_failover_target(row["id"], 1, root=state)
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
        {"agents": {}}, sessions.list_sessions(root=state),
        now=datetime.fromtimestamp(999, timezone.utc), **options,
    )
    retarget.assert_not_called()
    accounts[1]["windows"][0].update(used_percent=0, resets_at=19000)
    publish_agent_status_tick(
        {"agents": {}}, sessions.list_sessions(root=state),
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
    assert codex_failover.set_session_failover_target(row["id"], 2, root=state)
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
        {"agents": {}}, sessions.list_sessions(root=state),
        now=datetime.fromtimestamp(1000, timezone.utc), **options,
    )
    retarget.assert_called_once_with(row["id"], 2)

    retarget.reset_mock()
    if check == "badge":
        publish_agent_status_tick(
            {"agents": {}}, sessions.list_sessions(root=state),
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
            {"agents": {}}, sessions.list_sessions(root=state),
            now=datetime.fromtimestamp(2200, timezone.utc), **options,
        )
        retarget.assert_not_called()
        accounts[2]["windows"][0]["used_percent"] = 90
        publish_agent_status_tick(
            {"agents": {}}, sessions.list_sessions(root=state),
            now=datetime.fromtimestamp(2201, timezone.utc), **options,
        )
        retarget.assert_called_once_with(row["id"], 3)
        publish_agent_status_tick(
            {"agents": {}}, sessions.list_sessions(root=state),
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
        {"agents": {}}, before, now=datetime.fromtimestamp(reference, timezone.utc),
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
        assert codex_failover.set_session_failover_target(row["id"], 1, root=state)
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
            {"agents": {}}, sessions.list_sessions(root=state),
            now=datetime.fromtimestamp(reference, timezone.utc), state_dir=state,
            apply_outlines=False, activity_state={}, rate_limit_status=quota, harness_rates=[],
        )
        retarget.assert_called_once_with(running["id"], 1)
    finally:
        run(["tmux", "kill-server"], check=False, timeout=5)
    print(None)


def test_auto_failover_retargets_only_blocked_live_sessions(state, monkeypatch):
    """The existing retarget runs exactly for the blocked, live, targeted row.

    Parameters: state - isolated state root fixture; monkeypatch - fixture.
    Returns: None.
    """
    print(f"state={state}")
    blocked_row = _codex_row(state, instance="1", tmux_name="acc-a")
    healthy_row = _codex_row(state, instance="2", tmux_name="acc-b")
    same_row = _codex_row(state, instance="2", tmux_name="acc-c")
    dead_row = _codex_row(state, instance="1", tmux_name="acc-dead")
    grok_row = sessions.record_session(
        kind="grok",
        project_path=str(state),
        project_name="test",
        summary="grok",
        tmux_name="acc-g",
        root=state,
    )
    codex_failover.set_session_failover_target(blocked_row["id"], 2, root=state)
    codex_failover.set_session_failover_target(healthy_row["id"], 1, root=state)
    codex_failover.set_session_failover_target(same_row["id"], 2, root=state)
    codex_failover.set_session_failover_target(dead_row["id"], 2, root=state)
    codex_failover.set_session_failover_target(grok_row["id"], 2, root=state)

    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {
        "CX1": ("codex", 1), "CX2": ("codex", 2),
    })
    monkeypatch.setattr(
        codex_failover, "instance_blocked", lambda instance, _status, now=None, kind="codex": kind == "codex" and instance == 1
    )
    calls = []

    def fake_retarget(session_id, target):
        calls.append((session_id, target))
        return 0

    rows = sessions.list_sessions(root=state)
    live = {"acc-a", "acc-b", "acc-c", "acc-g"}
    performed = codex_failover.auto_failover_once(
        rows,
        quota={},
        tmux_has_session=lambda name: name in live,
        retarget_fn=fake_retarget,
    )
    # Only acc-a sits on the blocked instance 1 while targeting instance 2;
    # acc-b runs on the healthy instance 2, acc-c targets itself, acc-dead is
    # not live, and acc-g is not a Codex session.
    assert performed == [
        {
            "session_id": blocked_row["id"],
            "from_instance": 1,
            "to_instance": 2,
            "status": 0,
        }
    ]
    assert calls == [(blocked_row["id"], 2)]
    print(None)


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


def test_build_frame_clickable_line():
    """The CLICKABLE protocol line carries the note id and the 0/1 token.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert build_frame_clickable_line("n1", True) == "CLICKABLE n1 1"
    assert build_frame_clickable_line("n1", False) == "CLICKABLE n1 0"
    print(None)


def test_controller_sends_clickable_once_until_it_changes():
    """Unchanged click-target state is not re-sent on every poll.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    client = object.__new__(OutlineFrameController)
    client._active = set()
    client._labels = {}
    client._clickables = {}
    client._ages = {}
    client._tags = {}
    client._workflows = {}
    client._progress = {}
    written = []
    client._write = lambda line: (written.append(line), True)[1]

    assert client.clickable("n1", True) is True
    assert client.clickable("n1", True) is True
    assert client.clickable("n1", False) is True
    assert client.remove("n1") is True

    assert written == ["CLICKABLE n1 1", "CLICKABLE n1 0", "REMOVE n1"]
    assert client._clickables == {}
    print(None)


def test_clickable_state_is_resent_when_the_helper_respawns():
    """A respawned outline helper must receive CLICKABLE again.

    The controller dedups lines per note id; on helper respawn it clears the
    other per-note maps so everything is re-sent. ``_clickables`` must be
    cleared there too, otherwise the fresh helper never grabs the banner
    window and clicks stop working until the monitor restarts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import threading

    client = object.__new__(OutlineFrameController)
    client._active = {"n1"}
    client._labels = {"n1": "fp"}
    client._clickables = {"n1": "1"}
    client._ages = {}
    client._tags = {}
    client._workflows = {}
    client._progress = {}
    client._lock = threading.Lock()
    client._logger = None
    dead = MagicMock()
    dead.poll.return_value = 0
    fresh = MagicMock()
    fresh.poll.return_value = None
    client._process = dead
    client._spawn = lambda: fresh

    stdin = client._ensure()
    assert stdin is fresh.stdin
    assert client._clickables == {}
    assert client.clickable("n1", True) is True
    written = [call.args[0] for call in fresh.stdin.write.call_args_list]
    assert written == ["CLICKABLE n1 1\n"]
    print(None)


def test_helper_clickable_verb_stores_and_applies_flag(monkeypatch):
    """CLICKABLE lines update the remembered flag and the live frame host.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    app = object.__new__(OutlineHelperApp)
    app._clickable = {}
    app.frames = {}
    host = SimpleNamespace(set_clickable=MagicMock())
    app.frames["n1"] = host
    app._place_host = lambda _host: None

    app._handle_clickable(["CLICKABLE", "n1", "1"])
    assert app._clickable == {"n1": True}
    host.set_clickable.assert_called_once_with(True)

    app._handle_clickable(["CLICKABLE", "n1", "0"])
    assert app._clickable == {}
    host.set_clickable.assert_called_with(False)
    print(None)


def test_banner_ignores_a_click_during_account_change(state, monkeypatch):
    """A stale CX2 banner cannot change the session now registered on CX1.

    Parameters: state - isolated state root fixture; monkeypatch - patches account discovery.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {"CX1": ("codex", 1), "CX2": ("codex", 2)})
    row = _codex_row(state, instance="1", note_id="n1")
    banner = TerminalBannerHost(MagicMock(), "n1")
    banner.update_spec(BannerSpec("CX2", 0, (192, 132, 252)))
    banner.set_clickable(True)
    assert banner.record_click() is False
    assert banner.spec.prefix == "CX2"
    saved = sessions.get_session(row["id"], root=state)
    assert codex_failover.session_failover_target(saved) == 0
    assert codex_failover.read_pending_clicks(state) == []
    print(None)


def test_clickable_banner_grabs_and_regrabs_its_window(monkeypatch):
    """The passive grab follows the banner window across recreations.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper

    fake_x11 = MagicMock()
    monkeypatch.setattr(helper, "_X11", fake_x11)
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.spec = BannerSpec(prefix="CX1", deadline=0, rgb=(192, 132, 252))
    banner.win = 7
    banner._draw = object()
    banner._ensure_window = lambda: True
    banner._paint = lambda text, ascent: None

    banner.set_clickable(True)
    assert banner._click_window == 7
    assert fake_x11.XGrabButton.call_count == 2
    grabbed = [(call[0][1], call[0][3]) for call in fake_x11.XGrabButton.call_args_list]
    assert grabbed == [(1, 7), (3, 7)]

    # A recreated window re-grabs both buttons on the next placement.
    banner.win = 9
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)
    assert banner._click_window == 9
    grabbed = [(call[0][1], call[0][3]) for call in fake_x11.XGrabButton.call_args_list]
    assert grabbed == [(1, 7), (3, 7), (1, 9), (3, 9)]

    banner.set_clickable(False)
    assert banner._click_window == 0
    ungrabs = {call[0][1] for call in fake_x11.XUngrabButton.call_args_list}
    assert ungrabs == {1, 3}
    print(None)


def test_summary_controller_routes_banner_clicks_to_record(monkeypatch):
    """A left click on a clickable CX banner records a click, not a workflow toggle.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from summary_inline_x11 import Event, InlineSummaryController

    lib, display = MagicMock(), MagicMock()
    lib.XPending.side_effect = [1, 0]
    source = Event()
    source.button.type = 4
    source.button.button = 1
    source.button.window = 7
    lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(
        pointer, C.byref(source), C.sizeof(source)
    )
    controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
    banner = SimpleNamespace(win=7, clickable=True, record_click=MagicMock())
    workflow = SimpleNamespace(win=0, toggle_workflow_details=MagicMock())
    host = SimpleNamespace(
        spec=SimpleNamespace(x11_id=42, note_id="acc-a"), banner=banner, workflow=workflow
    )

    controller.poll({"acc-a": host})

    banner.record_click.assert_called_once_with()
    workflow.toggle_workflow_details.assert_not_called()

    # A non-clickable banner records nothing.
    banner.record_click.reset_mock()
    banner.clickable = False
    lib.XPending.side_effect = [1, 0]
    controller.poll({"acc-a": host})
    banner.record_click.assert_not_called()
    print(None)


def test_next_failover_target_wrap_restarts_instead_of_off():
    """wrap=True keeps the rotation going instead of switching off.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert codex_failover.next_failover_target(3, 1, [1, 2, 3], wrap=True) == 2
    assert codex_failover.next_failover_target(2, 1, [1, 2], wrap=True) == 2
    assert codex_failover.next_failover_target(0, 1, [1], wrap=True) == 0
    print(None)


def test_toggle_outline_failover_forever_persists_flag_and_target(state, monkeypatch):
    """Right-click toggles the forever flag and guarantees a concrete target.

    Parameters: state - isolated state root fixture; monkeypatch - patches account discovery.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {
        "CX1": ("codex", 1), "CX2": ("codex", 2), "CX3": ("codex", 3),
    })
    row = _codex_row(state, instance="1", note_id="n1")
    assert codex_failover.toggle_outline_failover_forever("n1", 1) == (2, True)
    stored = sessions.get_session(row["id"], root=state)
    assert stored["codex_failover_forever"] is True
    assert stored["codex_failover_target"] == 2
    # Toggling off keeps the target but clears the flag.
    assert codex_failover.toggle_outline_failover_forever("n1", 1) == (2, False)
    stored = sessions.get_session(row["id"], root=state)
    assert "codex_failover_forever" not in stored
    assert stored["codex_failover_target"] == 2
    # A stale banner (different displayed account) changes nothing.
    assert codex_failover.toggle_outline_failover_forever("n1", 2) is None
    print(None)


def test_forever_map_lists_only_flagged_codex_sessions(state):
    """failover_forever_by_outline_id exposes the flag per outline id.

    Parameters: state - isolated state root fixture.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance="1", note_id="n1", tmux_name="acc-a")
    _codex_row(state, instance="2", note_id="n2", tmux_name="acc-b")
    codex_failover.set_session_failover_forever(row["id"], True, root=state)
    rows = sessions.list_sessions(root=state)
    assert codex_failover.failover_forever_by_outline_id(rows) == {"n1": True}
    print(None)


def test_auto_failover_forever_cycles_without_clearing(state, monkeypatch):
    """Forever rows retarget round-robin on every hit and never clear the target.

    Parameters: state - isolated state root fixture; monkeypatch - fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    row = _codex_row(state, instance="1", tmux_name="acc-forever", note_id="n9")
    codex_failover.set_session_failover_forever(row["id"], True, root=state)
    codex_failover.set_session_failover_target(row["id"], 2, root=state)
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {
        "CX1": ("codex", 1), "CX2": ("codex", 2), "CX3": ("codex", 3),
    })
    blocked = {1}
    monkeypatch.setattr(
        codex_failover, "instance_blocked", lambda instance, _status, now=None, kind="codex": instance in blocked
    )
    calls = []

    def fake_retarget(session_id, target):
        calls.append((session_id, target))
        return 0

    rows = sessions.list_sessions(root=state)
    performed = codex_failover.auto_failover_once(
        rows,
        quota={},
        root=state,
        tmux_has_session=lambda name: True,
        retarget_fn=fake_retarget,
    )
    assert performed == [
        {
            "session_id": row["id"],
            "from_instance": 1,
            "to_instance": 2,
            "status": 0,
        }
    ]
    stored = sessions.get_session(row["id"], root=state)
    assert stored["codex_failover_target"] == 3
    assert codex_failover.session_failover_forever(stored) is True

    # The next tick after the switch moved the session onto instance 2
    # cycles again instead of stopping.
    blocked.clear()
    blocked.add(2)
    monkeypatch.setattr(
        codex_failover,
        "current_instance_of_row",
        lambda item: 2 if item.get("id") == row["id"] else 1,
    )
    rows = sessions.list_sessions(root=state)
    performed = codex_failover.auto_failover_once(
        rows,
        quota={},
        root=state,
        tmux_has_session=lambda name: True,
        retarget_fn=fake_retarget,
    )
    assert performed[0]["from_instance"] == 2
    assert performed[0]["to_instance"] == 3
    assert calls == [(row["id"], 2), (row["id"], 3)]
    stored = sessions.get_session(row["id"], root=state)
    assert stored["codex_failover_target"] == 1
    assert codex_failover.session_failover_forever(stored) is True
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


def test_parse_and_compose_codex_banner_forever_marker():
    """The ∞ marker round-trips through the parse and compose helpers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import parse_cli_banner
    from rate_limit_timer import cli_banner_identity

    assert parse_cli_banner("CX1→2∞ · 5h") == ("CX1", 2, True, " · 5h")
    assert parse_cli_banner("CX1→2 · 5h") == ("CX1", 2, False, " · 5h")
    assert parse_cli_banner("CX1∞") == ("CX1", 0, True, "")
    assert parse_cli_banner("CX1") == ("CX1", 0, False, "")
    assert parse_cli_banner("GK1") == ("GK1", 0, False, "")
    assert parse_cli_banner("VB1→CX2∞ · monthly") == ("VB1", "CX2", True, " · monthly")
    assert cli_banner_identity("CX1", 2, True) + " · 5h" == "CX1→2∞ · 5h"
    assert cli_banner_identity("CX1", 0, True) == "CX1∞"
    assert cli_banner_identity("CX1", 2, False) == "CX1→2"
    print(None)


def test_banner_background_teal_and_forever_flag():
    """Teal background tracks the target; the forever flag tracks the marker.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import BANNER_BG_RGB, CODEX_FAILOVER_BG_RGB, BannerSpec

    spec = BannerSpec("CX1→2∞", 0, (192, 132, 252))
    assert spec.background_rgb == CODEX_FAILOVER_BG_RGB
    assert spec.cycle_forever is True
    spec = BannerSpec("CX1→2", 0, (192, 132, 252))
    assert spec.background_rgb == CODEX_FAILOVER_BG_RGB
    assert spec.cycle_forever is False
    spec = BannerSpec("CX1∞", 0, (192, 132, 252))
    assert spec.background_rgb == BANNER_BG_RGB
    assert spec.cycle_forever is True
    print(None)


def test_banner_record_right_click_toggles_forever_marker(state, monkeypatch):
    """A right-click persists the toggle and repaints the badge with ∞.

    Parameters: state - isolated state root fixture; monkeypatch - fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {"CX1": ("codex", 1), "CX2": ("codex", 2)})
    row = _codex_row(state, instance="1", note_id="n1")
    banner = TerminalBannerHost(MagicMock(), "n1")
    banner.update_spec(BannerSpec("CX1", 0, (192, 132, 252)))
    banner.set_clickable(True)
    assert banner.record_right_click() is True
    assert banner.spec.prefix == "CX1→2∞"
    saved = sessions.get_session(row["id"], root=state)
    assert saved["codex_failover_forever"] is True
    assert saved["codex_failover_target"] == 2
    assert banner.record_right_click() is True
    assert banner.spec.prefix == "CX1→2"
    saved = sessions.get_session(row["id"], root=state)
    assert "codex_failover_forever" not in saved
    print(None)


def test_banner_record_click_preserves_forever_marker(state, monkeypatch):
    """A left-click cycles the target but keeps the ∞ forever marker.

    Parameters: state - isolated state root fixture; monkeypatch - fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {
        "CX1": ("codex", 1), "CX2": ("codex", 2), "CX3": ("codex", 3),
    })
    row = _codex_row(state, instance="1", note_id="n1")
    codex_failover.set_session_failover_forever(row["id"], True, root=state)
    codex_failover.set_session_failover_target(row["id"], 2, root=state)
    banner = TerminalBannerHost(MagicMock(), "n1")
    banner.update_spec(BannerSpec("CX1→2∞", 0, (192, 132, 252)))
    banner.set_clickable(True)
    banner._clicked_forever = True
    assert banner.record_click() is True
    assert banner.spec.prefix == "CX1→3∞"
    print(None)


def test_banner_paints_purple_outline_only_in_forever_mode(monkeypatch):
    """place() draws the purple square outline only when the ∞ marker is set.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper

    monkeypatch.setattr(helper, "_X11", MagicMock())
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.win = 7
    banner._draw = object()
    banner._ensure_window = lambda: True
    banner._paint = lambda text, ascent: None

    banner.spec = BannerSpec(prefix="CX1→2∞", deadline=0, rgb=(192, 132, 252))
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)
    display.paint_rect_outline.assert_called_once()
    args = display.paint_rect_outline.call_args[0]
    assert args[0] == 7
    assert args[3] == helper.CODEX_FAILOVER_FOREVER_RGB

    display.paint_rect_outline.reset_mock()
    banner.spec = BannerSpec(prefix="CX1→2", deadline=0, rgb=(192, 132, 252))
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=3.0)
    display.paint_rect_outline.assert_not_called()
    print(None)


def test_summary_controller_routes_right_clicks_to_record_right_click(monkeypatch):
    """A right click on a clickable CX banner toggles forever mode, not the target.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from summary_inline_x11 import Event, InlineSummaryController

    lib, display = MagicMock(), MagicMock()
    lib.XPending.side_effect = [1, 0]
    source = Event()
    source.button.type = 4
    source.button.button = 3
    source.button.window = 7
    lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(
        pointer, C.byref(source), C.sizeof(source)
    )
    controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
    banner = SimpleNamespace(
        win=7,
        clickable=True,
        record_click=MagicMock(),
        record_right_click=MagicMock(return_value=True),
    )
    workflow = SimpleNamespace(win=0, toggle_workflow_details=MagicMock())
    host = SimpleNamespace(
        spec=SimpleNamespace(x11_id=42, note_id="acc-a"), banner=banner, workflow=workflow
    )

    controller.poll({"acc-a": host}, on_banner_update=MagicMock())

    banner.record_right_click.assert_called_once_with()
    banner.record_click.assert_not_called()
    workflow.toggle_workflow_details.assert_not_called()
    print(None)


def test_console_clicks_cycle_all_available_cli_instances(state, monkeypatch):
    """Cycle Codex accounts and other authenticated CLIs through console badges.

    Parameters: state - isolated registry and status root; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    status_path = state / "agentic-cli-status" / "status.json"
    status_path.parent.mkdir()
    status_path.write_text(json.dumps({"clis": {
        "codex": {"enabled": True, "available": True, "instances": [
            {"id": 2, "available": True, "authenticated": True},
            {"id": 1, "available": True, "authenticated": True},
            {"id": 3, "available": True, "authenticated": False},
            {"id": 4, "available": False, "authenticated": True},
        ]},
        "vibe": {"enabled": True, "available": True},
        "grok": {"enabled": True, "available": True},
        "claude_code": {"enabled": False, "available": True},
        "openrouter": {"enabled": True, "available": False},
        "opencode_go": {"enabled": True, "available": True, "stale": True},
        "cursor": {"enabled": True, "available": True},
    }}))
    cx = _codex_row(state, note_id="cx")
    vb = sessions.record_session(
        kind="vibe", project_path=str(state), project_name="test", summary="Vibe",
        tmux_name="acc-vibe", root=state,
    )
    rows = sessions.list_sessions(root=state)
    assert codex_failover.clickable_outline_ids(rows) == {"cx", "acc-vibe"}

    for outline, identity, prefixes in (
        ("cx", "CX1", ["CX1→2", "CX1→VB1", "CX1→GK1", "CX1"]),
        ("acc-vibe", "VB1", ["VB1→CX1", "VB1→CX2", "VB1→GK1", "VB1"]),
    ):
        banner = TerminalBannerHost(MagicMock(), outline)
        banner.set_clickable(True)
        banner.update_spec(BannerSpec(identity, 0, (255, 255, 255)))
        for expected in prefixes:
            assert banner.record_click() is True, expected
            assert banner.spec.prefix == expected
        assert banner.record_right_click() is True
        assert banner.spec.prefix == f"{prefixes[0]}∞"

    targets = codex_failover.failover_targets_by_outline_id(sessions.list_sessions(root=state))
    assert targets == {"cx": 2, "acc-vibe": "CX1"}
    entries = [
        {"note_id": "cx", "kind": "codex", "codex_instance": 1},
        {"tmux_name": "acc-vibe", "kind": "vibe"},
    ]
    assert {key: badge.prefix for key, badge in terminal_banners_for_entries(
        entries, status={}, failover_targets=targets,
        failover_forever=codex_failover.failover_forever_by_outline_id(sessions.list_sessions(root=state)),
    ).items()} == {"cx": "CX1→2∞", "acc-vibe": "VB1→CX1∞"}

    assert codex_failover.cycle_outline_failover("cx", "VB1") is None
    assert codex_failover.cycle_outline_failover("acc-vibe", "invalid") is None
    assert codex_failover.session_failover_target(sessions.get_session(cx["id"], root=state)) == 2
    assert codex_failover.session_failover_target(sessions.get_session(vb["id"], root=state)) == "CX1"
    print(None)


def test_auto_failover_uses_existing_transfer_and_keeps_rotation(state, monkeypatch):
    """A blocked CX schedules a Vibe receiver, which can later switch back to CX.

    Parameters: state - isolated registry and poller roots; monkeypatch - subprocess fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    now = 1000
    source = _codex_row(state, note_id="cx")
    quota = {"clis": {
        "codex": {"enabled": True, "instances": [
            {"id": 1, "authenticated": True, "available": True, "windows": [
                {"label": "week", "used_percent": 100, "resets_at": now + 600},
            ]},
            {"id": 2, "authenticated": True, "available": False},
            {"id": 3, "authenticated": True, "available": True, "windows": [
                {"label": "5h", "used_percent": 25, "resets_at": now + 600},
            ]},
        ]},
        "vibe": {"enabled": True, "available": True, "windows": [
            {"label": "week", "used_percent": 25, "resets_at": now + 1000},
        ]},
    }}
    monkeypatch.setattr(codex_failover, "available_cli_instances",
                        lambda status=None: __import__("rate_limit_timer").available_cli_instances(quota))
    assert codex_failover.cycle_outline_failover("cx", "CX1") == 3
    assert codex_failover.cycle_outline_failover("cx", "CX1") == "VB1"
    assert codex_failover.toggle_outline_failover_forever("cx", "CX1") == ("VB1", True)

    commands = []
    receivers = []

    def transfer(command, **kwargs):
        """Simulate the existing transfer subprocess and its branded receiver row.

        Parameters: command - transfer argv; kwargs - subprocess options.
        Returns: the subprocess exit status.
        """
        print(f"command={command} kwargs={list(kwargs)}")
        commands.append(command[2:])
        if len(commands) == 1:
            result = SimpleNamespace(returncode=1)
            print(result)
            return result
        harness = command[command.index("--harness") + 1]
        previous = sessions.get_session(command[command.index("--source-session") + 1], root=state)
        receiver = sessions.record_session(
            kind="vibe" if harness == "va" else "codex", project_path=str(state),
            project_name="test", summary="receiver", tmux_name=f"acc-receiver-{len(commands)}",
            launch_env={
                sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: previous["tmux_name"],
                "ACC_CODEX_INSTANCE": command[-1] if harness == "ca" else "",
            }, root=state,
        )
        sessions.mark_transfer_source_session(previous["tmux_name"], root=state)
        receivers.append(receiver)
        result = SimpleNamespace(returncode=0)
        print(result)
        return result

    monkeypatch.setattr(codex_failover, "run_transfer_command", transfer)
    native = MagicMock(return_value=0)
    for moment, expected_status in ((now, 1), (now + 90, 0)):
        result = codex_failover.auto_failover_once(
            sessions.list_sessions(root=state), quota=quota, now=moment, root=state,
            tmux_has_session=lambda _: True, retarget_fn=native,
        )
        assert result == [{"session_id": source["id"], "from_instance": "CX1",
                           "to_instance": "VB1", "status": expected_status}]
        assert codex_failover.session_failover_target(
            sessions.get_session(source["id"], root=state)) == "VB1"
        if expected_status:
            assert receivers == []
            assert codex_failover.auto_failover_once(
                sessions.list_sessions(root=state), quota=quota, now=moment + 1,
                root=state, tmux_has_session=lambda _: True, retarget_fn=native,
            ) == []
    assert commands == [
        ["transfer", "--source-session", source["id"], "--harness", "va"],
        ["transfer", "--source-session", source["id"], "--harness", "va"],
    ]
    assert codex_failover.cycle_outline_failover("cx", "CX1") is None
    receiver = sessions.get_session(receivers[0]["id"], root=state)
    assert codex_failover.session_failover_forever(receiver)
    assert codex_failover.session_failover_target(receiver) == "CX1"

    quota["clis"]["vibe"]["windows"][0]["used_percent"] = 100
    # CX1 remains blocked. Recurring failover skips it and pins the eligible CX3.
    result = codex_failover.auto_failover_once(
        sessions.list_sessions(root=state), quota=quota, now=now + 95, root=state,
        tmux_has_session=lambda _: True, retarget_fn=native,
    )
    assert result == [{"session_id": receiver["id"], "from_instance": "VB1",
                       "to_instance": "CX3", "status": 0}]
    assert commands[-1] == [
        "transfer", "--source-session", receiver["id"], "--harness", "ca", "--codex-instance", "3",
    ]
    native.assert_not_called()
    print(None)


def test_cli_failover_background_distinguishes_cross_provider_destinations():
    """Render a distinct active background for Vibe, Codex and native retargets.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rgb = (192, 132, 252)
    backgrounds = {BannerSpec(label, 0, rgb).background_rgb for label in (
        "CX1", "CX1→2", "CX1→VB1", "VB1→CX2∞ · monthly",
    )}
    assert len(backgrounds) == 4
    assert BannerSpec("VB1→CX2∞ · monthly", 0, rgb).cycle_forever
    print(None)


def test_scheduled_handoff_captures_the_existing_tmux_context(state, monkeypatch):
    """Run the real transfer entrypoint in dry-run mode against an isolated pane.

    Parameters: state - isolated registry and tmux socket directory; monkeypatch - fixtures.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from pathlib import Path
    from shutil import copy2
    from subprocess import run

    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", str(state))
    source = _codex_row(state, note_id="cx")
    name = source["tmux_name"]
    sentinel = "Retain the task and this exact console context"
    native = copy2("/bin/sleep", state / "codex-native")
    run(["tmux", "new-session", "-d", "-s", name, "-c", str(state), "-e", "ACC_CODEX_INSTANCE=1",
         f"printf '%s\\n' '{sentinel}'; exec '{native}' 30"], check=True, timeout=5)
    try:
        pane = run(["tmux", "display-message", "-p", "-t", name, "#{pane_pid}"],
                   check=True, capture_output=True, text=True, timeout=5)
        executable = Path("/proc") / pane.stdout.strip() / "exe"
        for _ in range(50):
            if executable.readlink().name == "codex-native":
                break
            time.sleep(0.01)
        assert executable.readlink().name == "codex-native"
        now = 1000
        quota = {"clis": {
            "codex": {"enabled": True, "available": True, "authenticated": True,
                      "windows": [{"label": "week", "used_percent": 100, "resets_at": now + 600}]},
            "vibe": {"enabled": True, "available": True},
        }}
        monkeypatch.setattr(codex_failover, "available_cli_instances",
                            lambda status=None: __import__("rate_limit_timer").available_cli_instances(quota))
        assert codex_failover.cycle_outline_failover("cx", "CX1") == "VB1"
        completed = []

        def dry_run(command, **kwargs):
            """Intercept only the receiver launch, leaving transfer planning intact.

            Parameters: command - dispatcher argv; kwargs - subprocess options.
            Returns: the completed dry-run process.
            """
            print(f"command={command} kwargs={list(kwargs)}")
            result = run([*command, "--dry-run"], capture_output=True, text=True, **kwargs)
            completed.append(result)
            print(result)
            return result

        monkeypatch.setattr(codex_failover, "run_transfer_command", dry_run)
        attempts = codex_failover.auto_failover_once(
            sessions.list_sessions(root=state), quota=quota, now=now, root=state,
        )
        assert attempts == [{"session_id": source["id"], "from_instance": "CX1",
                             "to_instance": "VB1", "status": 0}], completed
        transcript_files = list((state / "tmp").glob("transfer-transcript*.md"))
        assert len(transcript_files) == 1
        assert sentinel in Path(transcript_files[0]).read_text()
        assert str(transcript_files[0]) in completed[0].stdout
        assert run(["tmux", "has-session", "-t", name], check=False, timeout=5).returncode == 0
    finally:
        run(["tmux", "kill-server"], check=False, timeout=5)
    print(None)




def test_alt_click_cycles_only_the_clicked_console(state, monkeypatch):
    """Alt+click is the plain click: only the clicked console's target changes.

    Two CX1 consoles and one CX2 console are registered; cycling cx-a moves
    only cx-a while the same-instance sibling cx-b keeps no target, and a
    stale badge is rejected without changes.

    Parameters: state - isolated state root fixture; monkeypatch - account discovery.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "available_cli_instances", lambda status=None: {
        "CX1": ("codex", 1), "CX2": ("codex", 2), "VB1": ("vibe", 1),
    })
    first = _codex_row(state, instance="1", note_id="cx-a", tmux_name="acc-a")
    second = _codex_row(state, instance="1", note_id="cx-b", tmux_name="acc-b")
    other = _codex_row(state, instance="2", note_id="cx-c", tmux_name="acc-c")

    assert codex_failover.cycle_outline_failover("cx-a", "CX1") == 2
    stored = sessions.get_session(first["id"], root=state)
    assert stored["codex_failover_target"] == 2
    for row in (second, other):
        stored = sessions.get_session(row["id"], root=state)
        assert "codex_failover_target" not in stored
        assert "cli_failover_target" not in stored

    # The next click advances from cx-a's own stored target; the sibling is
    # still untouched.
    assert codex_failover.cycle_outline_failover("cx-a", "CX1") == "VB1"
    stored = sessions.get_session(first["id"], root=state)
    assert stored["cli_failover_target"] == "VB1"
    stored = sessions.get_session(second["id"], root=state)
    assert "cli_failover_target" not in stored and "codex_failover_target" not in stored

    # A stale badge (displayed tag != live tag) is rejected and changes nothing.
    assert codex_failover.cycle_outline_failover("cx-a", "CX2") is None
    stored = sessions.get_session(first["id"], root=state)
    assert stored["cli_failover_target"] == "VB1"
    print(None)


def test_banner_has_no_group_alt_click_handler(state, monkeypatch):
    """The banner exposes only the single-console click and the right-click toggle.

    Parameters: state - isolated state root fixture; monkeypatch - account discovery.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    banner = TerminalBannerHost(MagicMock(), "n1")
    assert not hasattr(banner, "record_alt_click")
    assert callable(banner.record_click)
    assert callable(banner.record_right_click)
    print(None)


def test_summary_controller_routes_alt_clicks_to_record_click(monkeypatch):
    """Alt+left-click on a clickable CX banner records the same plain click.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from summary_inline_x11 import MOD1_MASK, Event, InlineSummaryController

    lib, display = MagicMock(), MagicMock()
    lib.XPending.side_effect = [1, 0]
    source = Event()
    source.button.type = 4
    source.button.button = 1
    source.button.window = 7
    source.button.state = MOD1_MASK
    lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(
        pointer, C.byref(source), C.sizeof(source)
    )
    controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
    banner = SimpleNamespace(
        win=7,
        clickable=True,
        record_click=MagicMock(return_value=True),
        record_right_click=MagicMock(),
    )
    workflow = SimpleNamespace(win=0, toggle_workflow_details=MagicMock())
    host = SimpleNamespace(
        spec=SimpleNamespace(x11_id=42, note_id="acc-a"), banner=banner, workflow=workflow
    )

    controller.poll({"acc-a": host}, on_banner_update=MagicMock())

    banner.record_click.assert_called_once_with()
    banner.record_right_click.assert_not_called()
    workflow.toggle_workflow_details.assert_not_called()

    # Without the Alt modifier the plain left-click path is unchanged.
    banner.record_click.reset_mock()
    source.button.state = 0
    lib.XPending.side_effect = [1, 0]
    controller.poll({"acc-a": host}, on_banner_update=MagicMock())
    banner.record_click.assert_called_once_with()
    banner.record_right_click.assert_not_called()
    print(None)


@pytest.mark.parametrize("preferred, offset, target, expected", [
    (1, 300, 2, []), (1, 301, 2, [2]), (2, 300, 2, [2]), (2, 300, 0, []),
])
def test_priority_routes_at_nearby_quota_resets(state, preferred, offset, target, expected):
    """Check that the preferred account wins nearby quota resets when available.

    Parameters: state - isolated state root; preferred - account chosen;
        offset - source reset offset in seconds; target - optional scheduled account; expected - successful destinations.
    Returns: None.
    """
    print(f"state={state} preferred={preferred} offset={offset} target={target} expected={expected}")
    from codex_account_instances import create_instance, run_instance_command

    create_instance(open_login=False)
    assert run_instance_command(["priority", str(preferred)]) == 0
    row = _codex_row(state)
    assert codex_failover.set_session_failover_target(row["id"], target, root=state)
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": account, "available": True, "authenticated": True, "windows": [
            {"label": "5h", "used_percent": 100, "resets_at": deadline},
        ]}
        for account, deadline in [(1, 1000 + offset), (2, 1000)]
    ]}}}
    options = dict(quota=quota, root=state, tmux_has_session=lambda _: True, retarget_fn=lambda *_: 0)
    assert codex_failover.auto_failover_once(sessions.list_sessions(root=state), now=999, **options) == []
    if preferred == 1 and offset == 300:
        # The poller has already replaced the earlier exhausted window.
        quota["clis"]["codex"]["instances"][1]["windows"][0].update(
            resets_at=19000, used_percent=0,
        )
    result = codex_failover.auto_failover_once(sessions.list_sessions(root=state), now=1000, **options)
    assert [attempt["to_instance"] for attempt in result] == expected
    print(None)


@pytest.mark.parametrize("source_account,weekly_used,short_used,expected", [
    (2, {1: 54, 2: 95, 3: 47}, {}, 3),
    (2, {1: 40, 2: 96, 3: 60}, {}, 1),
    (2, {1: 96, 2: 95, 3: 95}, {}, 1),
    (2, {1: 54, 2: 95, 3: 47}, {3: 100}, 1),
    (2, {1: 54, 2: 95, 3: 95}, {1: 100}, 0),
    (3, {1: 54, 2: 10, 3: 95}, {}, 1),
    (1, {1: 95, 2: 10, 3: 20}, {}, 0),
])
def test_weekly_floor_routes_to_cx1_or_cx3(
    state, monkeypatch, source_account, weekly_used, short_used, expected,
):
    """Route opted-in restricted panes and default launches to a verified CX1 or CX3.

    Parameters: state - isolated tracker root; monkeypatch - policy and poller patches;
        source_account - current and default account ID; weekly_used - weekly percentages used by account;
        short_used - five-hour percentages used by account; expected - eligible destination or zero.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} source_account={source_account} "
          f"weekly_used={weekly_used} short_used={short_used} expected={expected}")
    from codex_account_instances import create_instance, select_instance, selected_instance_id

    now = time.time()
    for _ in range(3):
        create_instance(open_login=False)
    select_instance(source_account)
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "5")
    source = _codex_row(state, instance=source_account, tmux_name="acc-floor-live")
    opted_out = _codex_row(state, instance=source_account, tmux_name="acc-floor-other")
    _codex_row(state, instance=source_account, tmux_name="acc-floor-closed")
    codex_failover.set_session_failover_target(source["id"], 4, root=state)
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": account, "authenticated": True, "available": True, "windows": [
            {"label": "week", "used_percent": weekly, "resets_at": now + 86400},
            {"label": "5h", "used_percent": short_used.get(account, 0), "resets_at": now + 3600},
        ]}
        for account, weekly in {**weekly_used, 4: 5}.items()
    ]}}}
    monkeypatch.setattr(codex_failover, "read_status", MagicMock(return_value=quota))
    retarget = MagicMock(return_value=0)
    rows = sessions.list_sessions(root=state)
    live = {source["tmux_name"], opted_out["tmux_name"]}
    results = codex_failover.auto_failover_once(
        rows, quota=quota, now=now, root=state, tmux_has_session=live.__contains__,
        retarget_fn=retarget,
    )
    assert {attempt["session_id"]: (attempt["from_instance"], attempt["to_instance"], attempt["status"])
            for attempt in results} == (
        {source["id"]: (source_account, expected, 0)} if expected else {}
    )
    assert sorted(call.args for call in retarget.call_args_list) == (
        [(source["id"], expected)] if expected else []
    )
    assert codex_failover.preferred_cx_launch() == expected
    assert selected_instance_id() == source_account

    quota["clis"]["codex"]["instances"][source_account - 1]["windows"][0]["resets_at"] = now
    retarget.reset_mock()
    assert codex_failover.auto_failover_once(
        rows, quota=quota, now=now, root=state,
        tmux_has_session=live.__contains__, retarget_fn=retarget,
    ) == []
    retarget.assert_not_called()
    assert codex_failover.preferred_cx_launch() == 0
    print(None)


@pytest.mark.parametrize(
    ("source_kind", "destination_kind", "source_tag", "destination_tag", "harness", "ag_model", "ag_block"),
    [
        ("codex", "antigravity", "CX1", "AG1", "aa", "", ""),
        ("antigravity", "codex", "AG1", "CX1", "ca", "Gemini 4 Neon", "5h"),
        ("antigravity", "codex", "AG1", "CX1", "ca", "Claude Sonnet 5.5", "Claude/GPT 5h"),
        ("antigravity", "codex", "AG1", "CX1", "ca", "Claude Sonnet 5.5", "5h"),
    ],
)
def test_antigravity_quota_failover(state, monkeypatch, source_kind, destination_kind,
                                    source_tag, destination_tag, harness, ag_model, ag_block):
    """Run a saved tile schedule through the real automatic transfer dispatcher.
    Parameters: state - isolated registry; monkeypatch - subprocess stub fixture;
        source_kind, destination_kind - ACC runtimes; source_tag, destination_tag -
        account identities; harness - expected receiver command; ag_model - source AG model;
        ag_block - exhausted AG quota window label, or empty for a healthy account.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} source_kind={source_kind} "
          f"destination_kind={destination_kind} source_tag={source_tag} "
          f"destination_tag={destination_tag} harness={harness} ag_model={ag_model} ag_block={ag_block}")
    source = sessions.record_session(
        kind=source_kind, project_path=str(state), project_name="test",
        summary="scheduled handoff", tmux_name="acc-quota-handoff",
        launch_env={"ACC_CODEX_INSTANCE": "1", "CODEX_AGENT_MODEL_NAME": ag_model}, root=state,
    )
    with sessions.locked_registry(root=state) as rows:
        rows["sessions"][source["id"]]["cli_failover_target"] = destination_tag
        rows["sessions"][source["id"]]["cli_failover_on_5h"] = True
    codex = {"id": 1, "authenticated": True, "available": True, "windows": [
        {"label": "5h", "used_percent": 100 if source_kind == "codex" else 10, "resets_at": 2000},
    ]}
    quota = {"clis": {
        "codex": {"enabled": True, "instances": [codex]},
        "antigravity": {"enabled": True, "available": True, "windows": [
            {"label": label, "used_percent": 100 if ag_block == label else 10, "resets_at": 2000}
            for label in ("5h", "Claude/GPT 5h")
        ]},
    }}
    transfer = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(codex_failover, "run_transfer_command", transfer)
    result = codex_failover.auto_failover_once(
        sessions.list_sessions(root=state), quota=quota, now=1000, root=state,
        tmux_has_session=lambda _: True,
    )
    if ag_model.startswith("Claude") and ag_block == "5h":
        assert result == []
        transfer.assert_not_called()
        assert sessions.get_session(source["id"], root=state)["cli_failover_target"] == destination_tag
    else:
        assert result == [{"session_id": source["id"], "from_instance": source_tag,
                           "to_instance": destination_tag, "status": 0}]
        expected = ["transfer", "--source-session", source["id"], "--harness", harness]
        if destination_kind == "codex":
            expected.extend(["--codex-instance", "1"])
        assert transfer.call_args.args[0][2:] == expected
    print(None)


@pytest.mark.parametrize(("window", "used", "resets", "allow_5h", "launch"), [
    ("5h", 100, 2000, False, False),
    ("5h", 100, 2000, True, True),
    ("week", 100, 2000, False, True),
    ("week", 100, 2000, True, True),
    ("week", 99.9, 2000, True, False),
    ("week", 100, 999, True, False),
    ("month", 100, 2000, False, False),
    ("month", 100, 2000, True, False),
])
def test_provider_handoff_uses_weekly_quota_with_optional_five_hour_trigger(
    state, monkeypatch, window, used, resets, allow_5h, launch,
):
    """Check which exhausted source windows can invoke a scheduled provider transfer.
    Parameters: state - isolated registry; monkeypatch - subprocess mock fixture;
        window - quota label; used - consumption; resets - reset timestamp;
        allow_5h - whether the schedule opts into 5h; launch - expected handoff.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} window={window} used={used} "
          f"resets={resets} allow_5h={allow_5h} launch={launch}")
    source = _codex_row(state)
    with sessions.locked_registry(root=state) as registry:
        row = registry["sessions"][source["id"]]
        row["cli_failover_target"] = "VB1"
        if allow_5h:
            row["cli_failover_on_5h"] = True
    quota = {"clis": {
        "codex": {"enabled": True, "instances": [
            {"id": 1, "available": True, "authenticated": True, "windows": [
                {"label": window, "used_percent": used, "resets_at": resets},
            ]},
        ]},
        "vibe": {"enabled": True, "available": True},
    }}
    transfer = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(codex_failover, "run_transfer_command", transfer)
    result = codex_failover.auto_failover_once(
        sessions.list_sessions(root=state), quota=quota, now=1000, root=state,
        tmux_has_session=lambda _: True,
    )
    if launch:
        assert result == [{"session_id": source["id"], "from_instance": "CX1",
                           "to_instance": "VB1", "status": 0}]
        assert transfer.call_args.args[0][2:] == [
            "transfer", "--source-session", source["id"], "--harness", "va",
        ]
    else:
        assert result == []
        transfer.assert_not_called()
        assert sessions.get_session(source["id"], root=state)["cli_failover_target"] == "VB1"
    print(None)


@pytest.mark.parametrize("used,receiver,off", [(84, 16, False), (100, 16, False), (100, 100, False), (100, 16, True)])
def test_cx2_inherits_native_toolbar_route(state, monkeypatch, used, receiver, off):
    """Apply CX2’s toolbar route even with a legacy console opt-out.
    Parameters: state - isolated registry; monkeypatch - retarget patch; used - CX2 usage;
        receiver - CX1 usage; off - explicit opt-out.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} used={used} receiver={receiver} off={off}")
    from agent_status_publisher import publish_agent_status_tick

    row = _codex_row(state, instance="2", note_id="cx-toolbar")
    if off:
        codex_failover.set_session_failover_target(row["id"], 0, root=state)
    accounts = [
        {"id": account, "failover_target": target, "available": True, "authenticated": True,
         "windows": [{"label": "5h", "used_percent": percent, "resets_at": 3000}]}
        for account, target, percent in ((1, 3, receiver), (2, 1, used), (3, 2, 100))
    ]
    quota = {"clis": {"codex": {"enabled": True, "selected": 1, "instances": accounts}}}
    retarget = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    syncer = MagicMock()
    publish_agent_status_tick(
        {"agents": {}}, sessions.list_sessions(root=state), now=datetime.fromtimestamp(1000, timezone.utc),
        state_dir=state, capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        outline_sync=syncer, activity_state={}, rate_limit_status=quota, harness_rates=[],
    )
    if used == 100 and receiver < 100:
        retarget.assert_called_once_with(row["id"], 1)
    else:
        retarget.assert_not_called()
    banner = syncer.sync.call_args.kwargs["rate_limit_timers"]["cx-toolbar"]
    spec = BannerSpec(banner.prefix, banner.deadline, banner.rgb, fallback=banner.fallback)
    assert spec.display_prefix == "CX2→1"
    print(None)


def test_click_cycles_from_inherited_route_and_cancels_stale_switch(state, monkeypatch):
    """Reject a stale registry snapshot and inherit the route on the next read.
    Parameters: state - isolated registry; monkeypatch - poller fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    row = _codex_row(state, instance="2", note_id="cx-click")
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": account, "authenticated": True, "available": True, "failover_target": 1,
         "windows": [{"label": "5h", "used_percent": percent, "resets_at": time.time() + 3600}]}
        for account, percent in ((1, 16), (2, 100))
    ]}}}
    monkeypatch.setattr(codex_failover, "read_status", lambda: quota)
    assert codex_failover.cycle_outline_failover("cx-click", 2) == 0
    retarget = MagicMock(return_value=0)
    assert codex_failover.auto_failover_once(
        [row], quota=quota, root=state, tmux_has_session=lambda _: True, retarget_fn=retarget,
    ) == []
    retarget.assert_not_called()
    assert codex_failover.failover_targets_by_outline_id(
        sessions.list_sessions(root=state), status=quota,
    ) == {"cx-click": 1}
    print(None)


@pytest.mark.parametrize("case,receiver", [
    ("scheduled", 2), ("inherited", 2), ("rotation", 3),
    ("idle", None), ("off", None), ("equal", None), ("later", None),
    ("weekly", None), ("short-pane", None), ("healthy-source", None),
    ("cancelled", None), ("credits", None), ("opt-out", 2), ("stale", None),
    ("priority", 3), ("ready", 2), ("floor", 3), ("floor-target", None),
])
def test_tick_moves_only_pending_turn_to_earlier_reset(state, monkeypatch, case, receiver):
    """Check blocked-account routing and the exact retry command on the first tick.

    Parameters: state - isolated registry; monkeypatch - process boundary fixture;
        case - route or quota condition; receiver - expected destination or no move.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} case={case} receiver={receiver}")
    from agent_status_publisher import publish_agent_status_tick
    from codex_account_instances import create_instance, run_instance_command

    create_instance(open_login=False)
    create_instance(open_login=False)
    rollout = state / ".codex/sessions/rollout-original.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    rollout.write_text("{}\n")
    row = sessions.record_session(
        kind="codex", project_path=str(state), project_name="test", summary="queued",
        tmux_name="acc-queued", launch_command=["codex"], runtime_session_id="original",
        launch_env={"ACC_CODEX_INSTANCE": "1", "CODEX_HOME": str(state / ".codex")},
        root=state,
    )
    if case == "floor":
        monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_INSTANCES", "1,2,3")
        assert codex_failover.set_session_failover_target(row["id"], 3, root=state)
    elif case == "priority":
        assert run_instance_command(["priority", "1"]) == 0
        assert codex_failover.set_session_failover_target(row["id"], 1, root=state)
    elif case == "opt-out":
        assert codex_failover.set_session_failover_target(row["id"], 0, root=state)
    elif case not in {"off", "inherited"}:
        assert codex_failover.set_session_failover_target(row["id"], 2, root=state)
    if case == "rotation":
        assert codex_failover.set_session_failover_forever(row["id"], True, root=state)
    accounts = [
        {"id": ident, "available": True, "authenticated": True,
         "windows": [{"label": "5h", "used_percent": 100, "resets_at": deadline}]}
        for ident, deadline in ((1, 2000), (2, 1500), (3, 1200))
    ]
    if case in {"floor", "floor-target"}:
        monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "5")
        for account in accounts:
            used = 100 if account["id"] == (1 if case == "floor" else 2) else 20
            account["windows"].append({"label": "week", "used_percent": used, "resets_at": 2000})
    if case in {"inherited", "opt-out"}:
        accounts[0]["failover_target"] = 2
    if case == "credits":
        accounts[1]["credits"] = {"blocked": True}
    if case == "stale":
        accounts[1]["stale"] = True
    if case == "ready":
        accounts[1]["windows"][0]["used_percent"] = 10
    if case == "healthy-source":
        accounts[0]["windows"][0]["used_percent"] = 10
    if case in {"equal", "later"}:
        accounts[1]["windows"][0]["resets_at"] = 2000 if case == "equal" else 2100
    if case == "weekly":
        accounts[1]["windows"].append({"label": "week", "used_percent": 100, "resets_at": 2500})
    seconds = 300 if case == "short-pane" else 1000
    pane = "" if case == "idle" else (
        f"Personal usage limit reached (Auto-continue is enabled)\n◦ Resuming in {seconds}s • esc to interrupt"
    )
    capture = MagicMock(side_effect=[pane, "› "] if case == "cancelled" else None, return_value=pane)
    monkeypatch.setattr(sessions, "tmux_has_session", lambda _: True)
    runner = MagicMock(return_value=SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(sessions.subprocess, "run", runner)
    publish_agent_status_tick(
        {"agents": {}}, sessions.list_sessions(root=state),
        now=datetime.fromtimestamp(1000, timezone.utc), state_dir=state,
        capture_pane=capture, tmux_has_session=lambda _: True, apply_outlines=False,
        activity_state={}, rate_limit_status={"clis": {"codex": {"enabled": True, "instances": accounts}}},
        harness_rates=[],
    )
    commands = [call.args[0] for call in runner.call_args_list if "respawn-pane" in call.args[0]]
    saved = sessions.get_session(row["id"], root=state)
    assert saved["launch_env"]["ACC_CODEX_INSTANCE"] == str(receiver or 1)
    assert len(commands) == int(receiver is not None)
    if receiver:
        assert commands[0][4] == "=acc-queued:0.0"
        assert "resume original" in commands[0][-1]
        assert "auto_resume_on_usage_limit=true" in commands[0][-1]
        assert "Continue the interrupted turn" in commands[0][-1]
    print(None)


def test_native_low_route(state):
    """Check exact five-hour boundary and schedule scoping.
    Parameters: state - isolated registry.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, note_id="early")
    row.update(codex_failover_target=2, cli_failover_on_5h=True)
    windows = [{"label": "5h", "used_percent": 95, "resets_at": 2000}]
    accounts = [dict(id=i, available=True, authenticated=True,
                     windows=windows if i == 1 else [dict(windows[0], used_percent=10)])
                for i in (1, 2, 3)]
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    tick = lambda: codex_failover.auto_failover_once(
        [row], quota=quota, now=1000, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, target: 0)
    assert tick() == []
    windows[0]["used_percent"] = 95.1
    assert tick() == [dict(session_id=row["id"], from_instance=1, to_instance=2, status=0)]
    row["cli_failover_on_5h"] = False
    assert tick() == []
    row["cli_failover_on_5h"] = True
    windows[0]["resets_at"] = 999
    assert tick() == []
    print(None)


def test_low_route_respects_cx1_schedule_on_exhaustion(state):
    """Follow a cycle through repeated tracker ticks.
    Parameters: state - isolated registry.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance=3)
    with sessions.locked_registry(state) as registry:
        registry["sessions"][row["id"]].update(codex_failover_target=2, cli_failover_on_5h=True)
    accounts = [dict(id=i, available=True, authenticated=True, failover_target=target,
                     windows=[dict(label="5h", used_percent=used, resets_at=2000)])
                for i, target, used in [(1, 3, 10), (2, 3, 10), (3, 2, 99)]]
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}

    def move(sid, target):
        """Simulate a successful native pane retarget.
        Parameters: sid - session id; target - account.
        Returns: zero exit status.
        """
        print(f"sid={sid} target={target}")
        with sessions.locked_registry(state) as registry:
            registry["sessions"][sid]["launch_env"]["ACC_CODEX_INSTANCE"] = str(target)
        print(0)
        return 0

    tick = lambda: codex_failover.auto_failover_once(
        [sessions.get_session(row["id"], root=state)], quota=quota, root=state, now=1000,
        tmux_has_session=lambda name: True, retarget_fn=move)
    assert tick()[0]["to_instance"] == 2
    accounts[1]["windows"][0]["used_percent"] = 98
    assert tick()[0]["to_instance"] == 1
    accounts[2]["windows"][0]["used_percent"] = 10
    accounts[0]["windows"][0]["used_percent"] = 100
    assert tick()[0]["to_instance"] == 3
    print(None)


def test_workspace_limit_follows_cx1_tile_with_legacy_off(state, monkeypatch):
    """Resume the waiting turn on CX3 for both old and newly bound CX1 panes.

    Parameters: state - isolated registry; monkeypatch - capture native retarget calls.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from agent_status_publisher import publish_agent_status_tick

    old = _codex_row(state, tmux_name="acc-old")
    peer = _codex_row(state, tmux_name="acc-peer")
    _codex_row(state, instance=2, tmux_name="acc-healthy")
    with sessions.locked_registry(state) as registry:
        registry["sessions"][old["id"]]["codex_failover_off"] = True
    accounts = [
        dict(id=account, authenticated=True, available=True, failover_target=target,
             windows=[dict(label="5h", used_percent=used, resets_at=16000)])
        for account, target, used in [(1, 3, 100), (2, 1, 1), (3, 2, 55)]
    ]
    retarget = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    syncer = MagicMock()
    pane = "Workspace usage limit reached (Auto-continue is enabled)\n◦ Resuming in 4h 09m 10s • esc to interrupt"
    publish_agent_status_tick(
        {"agents": {}}, sessions.list_sessions(root=state), now=datetime.fromtimestamp(1000, timezone.utc),
        state_dir=state, capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        outline_sync=syncer, activity_state={}, harness_rates=[],
        rate_limit_status={"clis": {"codex": {"enabled": True, "selected": 2, "instances": accounts}}},
    )
    assert sorted((call.args, call.kwargs) for call in retarget.call_args_list) == sorted(
        ((row["id"], 3), {"queued": True}) for row in (old, peer)
    )
    banners = syncer.sync.call_args.kwargs["rate_limit_timers"]
    for row in (old, peer):
        assert banners[row["tmux_name"]].prefix == "CX1→3"
    assert banners["acc-healthy"].prefix == "CX2→1"
    print(None)
