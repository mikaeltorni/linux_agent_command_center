"""Public quota display checks for the taskbar and Kitty."""
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import agent_status_publisher as publisher
from kitty_outline import rate_limited_outline_ids, resolve_outline_color
from rate_limit_timer import terminal_banners_for_entries


@pytest.mark.parametrize("peer,pink", [
    ("healthy", False), ("fraction", False), ("missing", False), ("unknown", False), ("stale", False),
    ("reset", False), ("credits", True), ("exhausted", True),
])
def test_provider_window_colors(tmp_path, monkeypatch, peer, pink):
    """Only paint CX2 windows pink if all logins are exhausted, independently of Vibe.

    Parameters: tmp_path - isolated tracker root; monkeypatch - external side effects;
        peer - status of the third registered login; pink - expected CX2 quota color.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} peer={peer} pink={pink}")
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", dict)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    deadline = now.timestamp() + 1800
    (tmp_path / "codex-instances.json").write_text(json.dumps({
        "instances": [{"id": i} for i in (1, 2, 3)],
    }))
    accounts = [
        dict(id=i, available=True, authenticated=True, windows=[
            dict(label="week" if i == 1 else "5h", used_percent=100, resets_at=deadline),
        ]) for i in (1, 2, 3)
    ]
    third = accounts[2]
    if peer == "missing":
        accounts.pop()
    elif peer == "healthy":
        third["windows"][0]["used_percent"] = 20
    elif peer == "fraction":
        third["windows"][0]["used_percent"] = 99.8
    elif peer == "unknown":
        third["windows"] = []
    elif peer == "stale":
        third["stale"] = True
    elif peer == "reset":
        third["windows"][0]["resets_at"] = now.timestamp()
    elif peer == "credits":
        third.update(windows=[], credits={"blocked": True})
    status = {"clis": {
        "codex": dict(enabled=True, selected=2, instances=accounts),
        "vibe": dict(enabled=True, windows=[dict(label="month", used_percent=100, resets_at=deadline)]),
    }}
    panes = {
        "acc-idle": "› Ask Codex to do anything",
        "acc-done": "─ Worked for 2m ─\n› ",
        "acc-draft": "› my draft",
        "acc-retry": "Personal usage limit reached (Auto-continue is enabled)\nResuming in 30m",
        "acc-vibe": "› ",
    }
    registry = [dict(id=name, tmux_name=name, kind="vibe" if name == "acc-vibe" else "codex",
                     launch_env={} if name == "acc-vibe" else {"ACC_CODEX_INSTANCE": "2"})
                for name in panes]
    registry[1]["launch_env"]["CODEX_AGENT_FEATURE_KEY"] = "finished"
    tracker = {"agents": {"finished": dict(kind="codex", token="finished", feature_key="finished",
                                          active_turn=False, active_completed_at=now.isoformat())}}
    syncer = MagicMock()
    snapshot = publisher.publish_agent_status_tick(
        tracker, registry, now=now, state_dir=tmp_path, activity_state={},
        tmux_has_session=lambda _: True, capture_pane=panes.get, outline_sync=syncer,
        rate_limit_status=status, harness_rates=[],
    )
    outline = syncer.sync.call_args.kwargs
    limited = rate_limited_outline_ids(outline["rate_limit_timers"])
    payload = json.loads((tmp_path / "model_status_bar.json").read_text())
    tiles = {row["tmux_name"]: row for group in payload["providers"] for row in group["agents"]}
    for name in panes:
        expected = pink or name == "acc-vibe"
        color = resolve_outline_color(None, outline["phases"][name], rate_limited=name in limited)
        assert (color.hex_rgb == "f472b6") == expected, (peer, name, color)
        if name in {"acc-idle", "acc-retry", "acc-vibe"}:
            assert (tiles[name]["phase"] == "RATE") == expected, (peer, name)
    if not pink:
        assert tiles["acc-idle"]["phase"] == "INIT"
        assert not tiles["acc-idle"]["queued_reset_at"]
        assert snapshot["by_tmux"]["acc-idle"]["rate_speech_deadline"] == deadline
        assert tiles["acc-retry"]["phase"] == "WAITING"
    assert tiles["acc-done"]["phase"] == "DONE"
    assert tiles["acc-draft"]["phase"] == "DRAFT"
    assert tiles["acc-retry"]["queued_reset_at"] == datetime.fromtimestamp(deadline, timezone.utc).isoformat()
    assert snapshot["by_tmux"]["acc-retry"]["phase_reason"] == "auto-continue-reset"
    assert outline["rate_limit_timers"]["acc-idle"].prefix == "CX2"
    print(None)


def test_banner_recovers_when_one_account_resets():
    """Clear the quota border immediately when another login regains capacity.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    accounts = [dict(id=i, windows=[dict(label="5h", used_percent=100, resets_at=1000 * i)])
                for i in (1, 2)]
    status = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    entries = [dict(kind="codex", codex_instance="2", tmux_name="acc-two")]
    for now, expected in [(999, True), (1000, False)]:
        banner = terminal_banners_for_entries(entries, status=status, now=now)["acc-two"]
        assert (banner.prefix, banner.limited) == ("CX2", expected), now
    print(None)
