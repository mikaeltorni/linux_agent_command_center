"""End-to-end monitor traffic and AFK rate freshness regression."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import agent_status_publisher as publisher
from test_afk_indicator_common import _load_afk_module
from test_agent_tracker_runtime_common import load_tracker_module


def test_measured_rate_survives_monitor_event_burst(tmp_path, monkeypatch, capsys):
    """Keep the projected limit visible while the monitor handles a burst of events.

    Parameters: tmp_path - isolated tracker root; monkeypatch - clock and pane probes;
        capsys - terminal traffic captured separately from suppressed monitor stdout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    tracker = load_tracker_module()
    afk = _load_afk_module("afk_rate_refresh")
    monkeypatch.setattr(afk, "provider_icon", lambda *args: None)
    leaked = set()
    sizes = []
    now = datetime.now(timezone.utc)
    started = (now - timedelta(minutes=4)).isoformat()
    state = {
        "agents": {"tok": {"token": "tok", "kind": "codex", "feature_key": "fk",
                           "active_turn": True, "active_started_at": started, "started_at": started}},
        "session_watch_initialized": True,
        "session_context": {"old": {"prompt": "private-state" + "x" * 640_000}},
    }
    registry = [{"id": "s2", "tmux_name": "acc-codex-s2", "kind": "codex",
                 "launch_env": {"ACC_CODEX_INSTANCE": "2", "ACC_FEATURE_KEY": "fk"}},
                {"id": "old", "tmux_name": "acc-old", "kind": "codex",
                 "launch_env": {"PROMPT": "private-bookmark" + "y" * 4_000_000}}]
    events = tmp_path / "events.jsonl"
    monkeypatch.setattr(tracker, "list_session_files", lambda: [events])
    monkeypatch.setattr(tracker, "list_sessions", lambda: registry)
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "sync_terminal_clocks", lambda entries: None)
    monkeypatch.setattr(publisher, "_resolve_kitty_targets", lambda notes: [])
    monkeypatch.setattr(publisher, "_sync_background_logos", lambda *args: None)
    outline = MagicMock()
    outline.sync.return_value = {}
    pane_state = {}
    probes = {"capture_pane": lambda name: "• Working (4m • esc to interrupt)",
              "tmux_has_session": lambda name: name == "acc-codex-s2"}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {})
    for tick, count in enumerate([0, 64, 0]):
        reference = now + timedelta(seconds=tick * 5)
        with events.open("a") as stream:
            stream.write('{"type":"event_msg","payload":{"type":"progress","text":"private-event"}}\n' * count)
        capsys.readouterr()
        with tracker.monitor_console():
            assert tracker.watch_session_logs_once(state) == 0
            assert tracker.announce_rate_limits_once(state, registry) == 0
            assert tracker.update_stopped_agents_from_panes(state, registry, now=reference, **probes) == 0
            snapshot = publisher.publish_agent_status_tick(
                state, registry, now=reference, state_dir=tmp_path, activity_state=pane_state,
                outline_sync=outline, **probes,
                rate_limit_status={}, harness_rates=[], persist_effort=False,
            )
        traffic = capsys.readouterr().err
        assert state["session_offsets"].get(str(events), 0) == events.stat().st_size
        assert snapshot["entries"][0]["run_active"]
        # A 1 MiB/s terminal drains the shared monitor stream while activity ages.
        published = datetime.fromisoformat(snapshot["updated_at"]).timestamp()
        elapsed = len(traffic.encode()) / 2**20
        monkeypatch.setattr(afk.time, "time", lambda: published + elapsed)
        rates = rendered_rates(afk, snapshot, published, now.timestamp() + 3600)
        assert len(rates) == 1 and rates[0].startswith("Projected limit"), (tick, elapsed, rates)
        sizes.append(len(traffic.encode()))
        leaked.update(key for key in ("private-state", "private-event", "private-bookmark") if key in traffic)
    assert max(sizes) < 128 * 1024, sizes
    assert not leaked
    print(None)


def rendered_rates(afk, snapshot, published, deadline):
    """Render a measured CX2 projection beside an idle account.

    Parameters: afk - dashboard module; snapshot - current tracker publication;
        published - activity observation epoch; deadline - measured depletion epoch.
    Returns: rate labels drawn across both account rows.
    """
    print(f"afk={afk} snapshot=<redacted> published={published} deadline={deadline}")
    window = {"label": "5h", "used_percent": 7, "resets_at": published + 17760,
              "exhaustion_at": deadline, "exhaustion_state": "active",
              "exhaustion_valid_until": published + 30}
    snapshot["codex_status"] = {"clis": {"codex": {"instances": [
        {"id": 1, "windows": [{"label": "5h", "used_percent": 0}]},
        {"id": 2, "windows": [window]},
    ]}}}
    canvas = MagicMock()
    afk.draw_dashboard(canvas, snapshot, viewport=(1800, 1100))
    labels = [str(call.kwargs.get("text")) for call in canvas.create_text.call_args_list]
    rates = [label for label in labels if label.startswith(("Projected limit", "Observed rate"))]
    print(rates)
    return rates


def test_rate_detail_is_continuous_while_running_and_hidden_when_idle():
    """Keep the last measured rate through poller gaps and hide every rate without a session.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    afk = _load_afk_module("afk_continuous_rate")
    now = 1794480000
    projected = {"used_percent": 40, "resets_at": now + 10800, "usage_rate": 0.01, "exhaustion_state": "active",
                 "exhaustion_at": now + 6000, "exhaustion_valid_until": now + 30}
    idle = {**projected, "exhaustion_state": "idle", "exhaustion_at": None, "exhaustion_valid_until": None}
    cases = [
        ("fresh", projected, "Projected limit"),
        ("late poller", {**projected, "exhaustion_valid_until": now - 300}, "Projected limit"),
        ("poller has not seen the new session", idle, "Projected limit"),
        ("overdue between readings", {**projected, "exhaustion_at": now - 5}, "Projected limit"),
        ("late flat", {**idle, "usage_rate": 0.0, "exhaustion_state": "flat"}, "Observed rate · 0%/h · no depletion"),
        ("never measured", {**idle, "usage_rate": None, "exhaustion_state": "estimating"}, "Observed rate · estimating"),
    ]
    for label in ("5h", "week"):
        for name, window, expected in cases:
            text, _ = afk.quota_rate_text({**window, "label": label}, now, False, True)
            assert text.startswith(expected), (label, name, text)
            assert afk.quota_rate_text({**window, "label": label}, now, False, False)[0] is None, (label, name)
    retained, _ = afk.quota_rate_text(idle, now, False, True)
    assert "1h40m" in retained, retained
    print(None)
