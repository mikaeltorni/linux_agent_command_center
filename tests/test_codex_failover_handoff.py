"""test_codex_failover checks: handoff scenarios (split from tests/test_codex_failover.py)."""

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
        quota["clis"]["codex"]["failover_target"] = "VB1"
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


def test_taskbar_update_cancels_stale_switch(state):
    """Reject a stale registry snapshot and inherit the route on the next read.
    Parameters: state - isolated registry.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state, instance="2", note_id="cx-click")
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": account, "authenticated": True, "available": True, "failover_target": 1,
         "windows": [{"label": "5h", "used_percent": percent, "resets_at": time.time() + 3600}]}
        for account, percent in ((1, 16), (2, 100))
    ]}}}
    with sessions.locked_registry(state) as registry:
        registry["sessions"][row["id"]]["codex_failover_target"] = 1
    retarget = MagicMock(return_value=0)
    assert codex_failover.auto_failover_once(
        [row], quota=quota, root=state, tmux_has_session=lambda _: True, retarget_fn=retarget,
    ) == []
    retarget.assert_not_called()
    assert codex_failover.failover_targets_by_outline_id(
        sessions.list_sessions(root=state), status=quota,
    ) == {"cx-click": 1}
    print(None)


@pytest.mark.parametrize("target,early,used,expected", [
    (3, False, 100, 3), (3, False, 98, None), (3, True, 98, 3),
    (None, False, 100, None), (9, False, 100, None),
])
def test_taskbar_owns_destination_and_trigger(state, monkeypatch, target, early, used, expected):
    """Apply the same tile to new panes and panes with stale local schedules.

    Parameters: state - isolated registry; monkeypatch - capture native retargets;
        target - tile destination; early - tile trigger; used - CX1 usage;
        expected - expected destination or no retarget.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch} target={target} early={early} used={used} expected={expected}")
    from agent_status_publisher import publish_agent_status_tick

    old = _codex_row(state, tmux_name="acc-old")
    peer = _codex_row(state, tmux_name="acc-peer")
    with sessions.locked_registry(state) as registry:
        registry["sessions"][old["id"]].update(
            codex_failover_target=2, codex_failover_forever=True, cli_failover_on_5h=True,
        )
    accounts = [
        dict(id=i, authenticated=True, available=True, failover_target=None,
             windows=[dict(label="5h", used_percent=used if i == 1 else 10, resets_at=2000)])
        for i in (1, 2, 3)
    ]
    accounts[0].update(failover_target=target, failover_on_5h=early)
    retarget = MagicMock(return_value=0)
    monkeypatch.setattr(codex_failover, "_default_retarget", retarget)
    syncer = MagicMock()
    before = sessions.list_sessions(root=state)
    publish_agent_status_tick(
        *_running_inputs(before), now=datetime.fromtimestamp(1000, timezone.utc),
        state_dir=state, capture_pane=lambda _: "› ", tmux_has_session=lambda _: True,
        outline_sync=syncer, activity_state={}, harness_rates=[],
        rate_limit_status={"clis": {"codex": {"enabled": True, "instances": accounts}}},
    )
    assert sorted(call.args for call in retarget.call_args_list) == (
        sorted((row["id"], expected) for row in (old, peer)) if expected else []
    )
    banners = syncer.sync.call_args.kwargs["rate_limit_timers"]
    for row in (old, peer):
        assert banners[row["tmux_name"]].prefix == ("CX1→3" if target == 3 else "CX1")
    assert sessions.list_sessions(root=state) == before
    print(None)


def test_publisher_ignores_old_outline_clicks(state, monkeypatch):
    """Leave a taskbar schedule untouched by stale click journals and helper input.

    Parameters: state - isolated registry; monkeypatch - verified alternatives.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    from agent_status_publisher import publish_agent_status_tick

    row = _codex_row(state, note_id="old-click")
    (state / "outline_clicks.jsonl").write_text('{"note_id":"old-click","at":1}\n')
    monkeypatch.setattr(codex_failover, "available_cli_instances",
                        lambda status=None: {"CX1": ("codex", 1), "CX2": ("codex", 2)})
    syncer = MagicMock()
    publish_agent_status_tick(
        {"agents": {}}, [row], state_dir=state, capture_pane=lambda _: "› ",
        tmux_has_session=lambda _: True, outline_sync=syncer, activity_state={},
        rate_limit_status={}, harness_rates=[],
    )
    assert sessions.get_session(row["id"], root=state) == row
    assert not syncer.sync.call_args.kwargs.get("clickable_labels")
    assert syncer.sync.call_args.kwargs["rate_limit_timers"]["old-click"].prefix == "CX1"
    print(None)


@pytest.mark.parametrize("source,target,used", [(1, 3, 99), (3, 2, 95)])
def test_protected_incoming_transfer(state, source, target, used):
    """Keep automatic transfers out of the receiving account's reserve.
    Parameters: state - isolated registry; source - sender; target - receiver; used - five-hour usage.
    Returns: None.
    """
    print(f"state={state} source={source} target={target} used={used}")
    row = _codex_row(state, instance=source)
    accounts = [
        dict(id=i, available=True, authenticated=True, failover_target=route, failover_on_5h=i != 1,
             windows=[dict(label="5h", used_percent=used if i == target else 100, resets_at=2000)])
        for i, route in [(1, 3), (2, 1), (3, 2)]
    ]
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    move = MagicMock(return_value=0)
    tick = lambda: codex_failover.auto_failover_once(
        [row], quota=quota, now=1000, tmux_has_session=lambda name: True, retarget_fn=move)
    assert tick() == []
    move.assert_not_called()
    assert sessions.get_session(row["id"], root=state)["launch_env"]["ACC_CODEX_INSTANCE"] == str(source)
    accounts[target - 1]["windows"][0]["used_percent"] = 94
    assert tick() == [dict(session_id=row["id"], from_instance=source, to_instance=target, status=0)]
    move.assert_called_once_with(row["id"], target)
    print(None)
