"""Public checks for the Codex weekly quota floor."""

import pytest

from test_acc_help import _reference, tracker


def test_weekly_floor_configuration(tmp_path, monkeypatch, capsys):
    """Query, persist, override and clear the threshold using ACC commands.

    Parameters: tmp_path - isolated tracker state; monkeypatch - env overrides;
        capsys - captured command output.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", raising=False)
    for argv, status, expected in (
        ([], 0, "off"),
        (["5"], 0, "5%"),
        (["-1"], 2, "between 0 and 100"),
        (["101"], 2, "between 0 and 100"),
        (["nan"], 2, "between 0 and 100"),
        ([], 0, "5%"),
    ):
        args = tracker.parse_args(["cx-weekly-floor", *argv])
        assert args.func(args) == status, argv
        output = capsys.readouterr()
        assert expected in output.out + output.err, argv
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "7.5")
    args = tracker.parse_args(["cx-weekly-floor"])
    assert args.func(args) == 0
    assert "7.5%" in capsys.readouterr().out
    monkeypatch.delenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT")
    args = tracker.parse_args(["cx-weekly-floor", "--clear"])
    assert args.func(args) == 0
    assert "off" in capsys.readouterr().out
    print(None)


@pytest.mark.parametrize("topic", ["cx-weekly-floor", "env"])
def test_weekly_floor_help(topic):
    """Expose the configuration command through the public help topics.

    Parameters: topic - ACC help topic to render.
    Returns: None.
    """
    print(f"topic={topic}")
    text = _reference(topic)
    assert "cx-weekly-floor" in text
    assert "remaining" in text
    print(None)


@pytest.mark.parametrize("account", [2, 3])
@pytest.mark.parametrize("used, reset_delta, blocked", [
    (95, 3600, True), (96, 3600, True), (95, -1, False), (94.9, 3600, False),
])
def test_weekly_floor_switching_and_visibility(
    tmp_path, monkeypatch, capsys, account, used, reset_delta, blocked,
):
    """Apply the same weekly reset boundary to launches, switchers and AFK quota rows.

    Parameters: tmp_path - isolated tracker state; monkeypatch - env and launch patches;
        capsys - captured command output; account - protected account to check;
        used - weekly percentage used;
        reset_delta - seconds until reset; blocked - expected weekly restriction.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys} account={account} used={used} reset_delta={reset_delta} blocked={blocked}")
    import json
    import time
    from unittest.mock import Mock

    import codex_account_instances as accounts
    from acc_afk_indicator import codex_limit_lines
    from codex_failover import failover_targets_by_outline_id
    from rate_limit_timer import available_cli_instances, status_file_path
    from tracker_sessions import get_session, record_session

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "5")
    monkeypatch.delenv(accounts.INSTANCE_ENV, raising=False)
    monkeypatch.setattr(tracker, "launch_agent", Mock(return_value=0))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", Mock())
    monkeypatch.setattr(tracker, "append_log", Mock())
    accounts.create_instance(open_login=False)
    accounts.create_instance(open_login=False)
    readings = {1: (97, 3600), 2: (10, 3600), 3: (10, 3600)}
    readings[account] = (used, reset_delta)
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": instance, "authenticated": True, "available": True, "windows": [{
            "label": "week", "used_percent": percent, "resets_at": time.time() + reset,
        }]}
        for instance, (percent, reset) in readings.items()
    ]}}}
    path = status_file_path()
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    expected = [instance for instance in (1, 2, 3) if not blocked or instance != account]
    capsys.readouterr()
    assert accounts.run_instance_command(["list", "--json"]) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)["instances"]] == expected
    assert list(available_cli_instances(status)) == [f"CX{account}" for account in expected]
    assert [row[0] for row in codex_limit_lines(status, 3, set())] == [f"CX{account}" for account in expected]
    transcript = tmp_path / ".codex/sessions/2026/12/09/rollout-thread-weekly-floor.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text('{"type":"session_meta"}\n')
    row = record_session(
        kind="codex", project_path=str(tmp_path), project_name="test", summary="weekly floor",
        tmux_name="acc-weekly-floor-test", launch_env={accounts.INSTANCE_ENV: "1"},
        runtime_session_id="thread-weekly-floor", root=tmp_path,
    )
    status["clis"]["codex"]["instances"][0]["failover_target"] = account
    assert failover_targets_by_outline_id([row], status=status) == (
        {} if blocked else {"acc-weekly-floor-test": account}
    )
    for command in (
        ["ca", "instance", "retarget", str(account), "--session", row["id"], "--no-reload"],
        [f"cat{account}"],
        [f"cx{account}", "hello world"],
    ):
        assert tracker.main(command) == (2 if blocked else 0), command
    selected = 1 if blocked else account
    assert get_session(row["id"], root=tmp_path)["launch_env"][accounts.INSTANCE_ENV] == str(selected)
    assert accounts.selected_instance_id() == selected
    assert tracker.launch_agent.call_count == (0 if blocked else 1)
    assert tracker.main(["cx1", "use the primary account"]) == 0
    assert tracker.launch_agent.call_count == (1 if blocked else 2)
    print(None)


@pytest.mark.parametrize("account", [2, 3])
def test_weekly_floor_keeps_top_left_console_badge_while_hiding_afk_menu(
    tmp_path, monkeypatch, account,
):
    """Keep CX2/CX3 top-left console badges visible while hiding restricted AFK rows and targets.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment overrides;
        account - protected Codex account at the weekly floor.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} account={account}")
    from acc_afk_indicator import codex_limit_lines
    from rate_limit_timer import CODEX_INSTANCE_RGB, EMPTY_RGB, terminal_banners_for_entries

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "5")
    now = 1_797_443_500.0
    monkeypatch.setattr("acc_afk_indicator.time.time", lambda: now)
    other = 3 if account == 2 else 2
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 1, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 10.0, "resets_at": now + 3600},
            {"label": "week", "used_percent": 30.0, "resets_at": now + 86400},
        ]},
        {"id": account, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 50.0, "resets_at": now + 3600},
            {"label": "week", "used_percent": 98.0, "resets_at": now + 86400},
        ]},
        {"id": other, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 100.0, "resets_at": now + 3600},
            {"label": "week", "used_percent": 95.0, "resets_at": now + 86400},
        ]},
    ]}}}
    entries = [
        {"kind": "codex", "note_id": "n1", "codex_instance": "1"},
        {"kind": "codex", "note_id": "n-restricted", "codex_instance": str(account)},
        {"kind": "codex", "note_id": "n-limited", "codex_instance": str(other)},
        {"kind": "codex", "note_id": "n-to-cx1", "codex_instance": str(account)},
    ]
    banners = terminal_banners_for_entries(
        entries,
        status=status,
        now=now,
        failover_targets={"n1": account, "n-restricted": other, "n-to-cx1": 1},
        preferred_codex=account,
    )
    assert set(banners) == {"n1", "n-restricted", "n-limited", "n-to-cx1"}
    assert banners["n1"].prefix == "CX1"
    assert banners["n-restricted"].prefix == f"CX{account}"
    assert banners["n-restricted"].rgb == CODEX_INSTANCE_RGB
    assert banners["n-restricted"].limited is False
    assert banners["n-restricted"].preferred is False
    assert banners["n-limited"].prefix == f"CX{other}"
    assert banners["n-limited"].rgb == EMPTY_RGB
    # The account label stays red. CX1 still has quota, so the border stays clear.
    assert banners["n-limited"].limited is False
    assert banners["n-to-cx1"].prefix == f"CX{account}→1"
    assert [row[0] for row in codex_limit_lines(status, 3, set())] == ["CX1"]
    print(None)

