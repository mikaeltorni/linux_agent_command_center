"""test_codex_failover checks: routing scenarios (split from tests/test_codex_failover.py)."""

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


def test_auto_failover_uses_receiving_provider_tile(state, monkeypatch):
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
    quota["clis"]["codex"]["instances"][0]["failover_target"] = "VB1"
    quota["clis"]["vibe"]["failover_target"] = "CX3"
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
            sessions.get_session(source["id"], root=state)) == 0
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
    receiver = sessions.get_session(receivers[0]["id"], root=state)
    assert codex_failover.session_failover_target(receiver) == 0
    assert codex_failover.failover_targets_by_outline_id(
        [receiver], status=quota,
    ) == {receiver["tmux_name"]: "CX3"}

    quota["clis"]["vibe"]["windows"][0]["used_percent"] = 100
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
    assert _seed_target(row["id"], target, root=state)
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
    _seed_target(source["id"], 4, root=state)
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
        _seed_target(row["id"], 0, root=state)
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
        *_running_inputs(sessions.list_sessions(root=state)), now=datetime.fromtimestamp(1000, timezone.utc),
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


@pytest.mark.parametrize("case,receiver", [
    ("scheduled", 2), ("inherited", 2), ("rotation", 2),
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
        assert _seed_target(row["id"], 3, root=state)
    elif case == "priority":
        assert run_instance_command(["priority", "1"]) == 0
        assert _seed_target(row["id"], 1, root=state)
    elif case == "opt-out":
        assert _seed_target(row["id"], 0, root=state)
    elif case not in {"off", "inherited"}:
        assert _seed_target(row["id"], 2, root=state)
    if case == "rotation":
        with sessions.locked_registry(state) as registry:
            registry["sessions"][row["id"]]["codex_failover_forever"] = True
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
    accounts = [dict(id=i, available=True, authenticated=True, failover_target=target, failover_on_5h=i != 1,
                     windows=[dict(label="5h", used_percent=used, resets_at=2000)])
                for i, target, used in [(1, 3, 10), (2, 1, 10), (3, 2, 99)]]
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
    # The test retarget changes only the pin. The worker must not write a forced next hop.
    assert sessions.get_session(row["id"], root=state)["codex_failover_target"] == 2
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
