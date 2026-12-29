"""Public ACC status checks for OpenCode v2."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from agent_status_publisher import build_agent_status_entries


START = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
BUSY = int(START.timestamp() * 1000)


@pytest.fixture
def native(tmp_path):
    """Provide an isolated native session and its ACC launch record.
    Parameters: tmp_path - disposable data home.
    Returns: database and registered launch.
    """
    print(f"tmp_path={tmp_path}")
    directory = tmp_path / "opencode"
    directory.mkdir()
    db = sqlite3.connect(directory / "opencode.db")
    db.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY, time_busy INTEGER, time_idle INTEGER)")
    db.executemany("INSERT INTO session_v2 VALUES (?, ?, ?)", [
        ("ses_main", BUSY, None), ("ses_peer", BUSY + 3000, BUSY - 5000),
    ])
    db.commit()
    reg = {
        "kind": "opencode", "id": "test", "tmux_name": "acc-opencode-test",
        "launch_env": {"XDG_DATA_HOME": str(tmp_path)}, "runtime_session_id": "",
        "launch_command": ["opencode", "--session", "ses_main"],
    }
    print(db, reg)
    yield db, reg
    db.close()
    print(None)


def sample(reg, seconds, pane, activity):
    """Poll the public publisher as a live pane changes.
    Parameters: reg - launch row; seconds - offset from start; pane - text; activity - monitor state.
    Returns: one status entry.
    """
    print(f"reg={reg} seconds={seconds} pane={pane} activity={activity}")
    row = build_agent_status_entries(
        {"agents": {}}, [reg], now=START + timedelta(seconds=seconds),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, activity_state=activity, rate_limit_status={},
    )[0]
    print(row)
    return row


def test_native_clock_survives_redraw_restart_and_stops_at_idle(native):
    """Use exact native intervals through missing hooks, idle, resume and a peer.
    Parameters: native - isolated OpenCode database and launch.
    Returns: None.
    """
    print(f"native={native}")
    db, reg = native
    activity = {}
    for second, pane, store in [(900, "esc interrupt", activity), (950, "", activity), (970, "", {})]:
        row = sample(reg, second, pane, store)
        assert row.phase == "RUNNING", second
        assert row.run_started_at == row.task_started_at == START, second
    db.execute("UPDATE session_v2 SET time_idle=? WHERE id='ses_main'", (BUSY + 980000,))
    db.commit()
    done = sample(reg, 990, "esc interrupt", activity)
    assert done.phase == "DONE" and done.run_started_at is None
    peer = sample(dict(reg, runtime_session_id="ses_peer"), 991, "", {})
    assert peer.run_started_at == START + timedelta(seconds=3)
    db.execute("UPDATE session_v2 SET time_busy=? WHERE id='ses_main'", (BUSY + 1000000,))
    db.commit()
    assert sample(reg, 1010, "", activity).run_started_at == START + timedelta(seconds=1000)
    print(None)


def test_goal_in_snapshot_and_taskbar(native):
    """Show only the current native objective, even while the footer redraws.
    Parameters: native - isolated OpenCode database and launch.
    Returns: None.
    """
    print(f"native={native}")
    import json
    from acc_model_status_bar import build_model_status_payload

    db, reg = native
    db.execute("CREATE TABLE session_message(session_id TEXT, time_created INTEGER, type TEXT, data TEXT)")
    for session, offset, objective in [
        ("ses_main", -5000, "Previous"), ("ses_main", 9, "Repair clocks"), ("ses_peer", 3010, "Other"),
    ]:
        data = {"metadata": {"source": "goal", "goalID": objective},
                "text": f"Instructions\n<untrusted_objective>\n{objective}\n</untrusted_objective>"}
        db.execute("INSERT INTO session_message VALUES (?, ?, 'synthetic', ?)",
                   (session, BUSY + offset, json.dumps(data)))
    db.commit()
    for pane in ["esc interrupt     ◎ goal · 94.0K (47%)  ctrl+p commands", ""]:
        row = sample(reg, 900, pane, {})
        assert row.goal_active, pane
        now = START + timedelta(seconds=900)
        payload = build_model_status_payload([row.as_dict(now=now)], [reg], now=now)
        agent = payload["providers"][0]["agents"][0]
        assert agent["goal_active"] and agent["session_context"] == {"kind": "goal", "text": "Repair clocks"}
    db.execute("UPDATE session_v2 SET time_idle=?", (BUSY + 901000,))
    db.commit()
    assert not sample(reg, 905, "", {}).goal_active
    db.execute("UPDATE session_v2 SET time_busy=?", (BUSY + 910000,))
    db.commit()
    assert not sample(reg, 920, "discussion of ◎ goal", {}).goal_active
    assert sample(reg, 921, "esc interrupt   ◎ goal · 1K", {}).goal_active
    print(None)


def test_tmux_timer_ticks_between_polls_and_restores_status(native, tmp_path, monkeypatch):
    """Render a goal clock on a private tmux server and preserve its previous status.
    Parameters: native - isolated session; tmp_path - state root; monkeypatch - environment isolation.
    Returns: None.
    """
    print(f"native={native} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import re
    import subprocess
    import time
    from agent_status_publisher import publish_agent_status_tick

    db, reg = native
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path))
    tmux = lambda *args: subprocess.check_output(["tmux", *args], text=True).strip()
    name = reg["tmux_name"]
    before = int(time.time()) - 3661
    db.execute("UPDATE session_v2 SET time_busy=?", (before * 1000,))
    db.commit()
    activity = {}
    poll = lambda pane="esc interrupt   ◎ goal · 1K": publish_agent_status_tick(
        {"agents": {}}, [reg], capture_pane=lambda _: pane,
        state_dir=tmp_path, activity_state=activity, rate_limit_status={}, harness_rates=[],
        apply_outlines=False, persist_effort=False,
    )
    tmux("-f", "/dev/null", "new-session", "-d", "-s", name, "sleep 60")
    try:
        tmux("set", "-t", name, "status-right", "custom")
        tmux("set", "-t", name, "status-interval", "9")
        tmux("new-session", "-d", "-s", "peer", "sleep 60")
        original = tmux("show", "-Avt", "peer", "status-right")
        poll()
        assert tmux("show", "-vt", name, "status-interval") == "1"
        assert int(tmux("show", "-Avt", name, "status-right-length")) >= 56
        for _ in range(2):
            low = int(time.time()) - before
            shown = tmux("display", "-pt", name, "#{T:status-right}")
            match = re.fullmatch(r"Goal (\d+):(\d\d):(\d\d) +custom", shown)
            assert match, shown
            h, m, s = map(int, match.groups())
            assert low <= h * 3600 + m * 60 + s <= int(time.time()) - before
            time.sleep(1.05)
        activity.clear()
        poll()
        assert tmux("display", "-pt", name, "#{T:status-right}").count("Goal") == 1
        poll("Waiting for user input")
        assert tmux("display", "-pt", name, "#{T:status-right}").startswith("Paused 1:01:")
        poll("esc interrupt")
        assert tmux("display", "-pt", name, "#{T:status-right}").startswith("Run 1:01:")
        db.execute("UPDATE session_v2 SET time_idle=?", (int(time.time() * 1000),))
        db.commit()
        poll()
        assert tmux("show", "-vt", name, "status-right") == "custom"
        assert tmux("show", "-vt", name, "status-interval") == "9"
        assert tmux("show", "-vt", name, "status-right-length") == ""
        assert tmux("show", "-Avt", "peer", "status-right") == original
    finally:
        tmux("kill-server")
    print(None)


def test_free_limit_peers_and_retry(native, tmp_path, monkeypatch):
    """Match borders, tiles and automatic attempts to each last native result.
    Parameters: native - isolated sessions; tmp_path - tracker root; monkeypatch - tmux isolation.
    Returns: None.
    """
    print(f"native={object.__repr__(native)} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    import subprocess
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label
    from test_opencode_free_continue import FakeTmux
    from rate_limit_timer import terminal_banners_for_entries

    monkeypatch.delenv("ACC_OPENCODE_FREE_AUTOCONTINUE", raising=False)
    db, reg = native
    db.execute("CREATE TABLE session_message(session_id TEXT, time_created INTEGER, type TEXT, data TEXT)")
    db.execute("UPDATE session_v2 SET time_idle=?", (BUSY + 5000,))
    db.execute("INSERT INTO session_v2 VALUES ('ses_compact', ?, ?)", (BUSY, BUSY + 5000))
    now = START + timedelta(seconds=10)
    epoch = now.timestamp()
    status = {"clis": {"opencode_free": {"available": True, "free_tier": True,
              "windows": [{"label": "24h", "used_percent": 100, "resets_at": epoch + 7200}]}}}
    rows, panes = [], {}
    for key, delay in [('main', None), ('peer', 65), ('compact', 95)]:
        name = f"acc-opencode-{key}"
        identity = f"ses_{key}"
        rows.append(dict(reg, id=key, tmux_name=name, runtime_session_id=identity))
        panes[name] = ("Free usage limit reached." if key == 'compact' else
                       "You've used today's free messages. They reset at 2:40 PM.")
        db.execute("INSERT INTO session_message VALUES (?, ?, 'user', ?)",
                   (identity, BUSY + 4000, '{"text":"continue"}'))
        data = {"outcome": "success"} if delay is None else {
            "outcome": "failed", "error": {"type": "provider.free-limit", "retryAfterMs": delay * 1000}}
        db.execute("INSERT INTO session_message VALUES (?, ?, 'idle', ?)",
                   (identity, BUSY + 5000, json.dumps(data)))
    db.commit()
    entries = build_agent_status_entries(
        {"agents": {}}, rows, now=now, capture_pane=panes.get, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, activity_state={}, rate_limit_status=status,
    )
    published = [entry.as_dict(now=now) for entry in entries]
    payload = build_model_status_payload(published, rows, now=now)
    tiles = {agent["tmux_name"]: agent for agent in payload["providers"][0]["agents"]}
    for poll in [status, {}]:
        banners = terminal_banners_for_entries(published, status=poll, now=epoch)
        for key, seconds in [('main', 0), ('peer', 60), ('compact', 90)]:
            name = f"acc-opencode-{key}"
            tile, banner = tiles[name], banners[name]
            assert banner.limited is bool(seconds), key
            assert banner.deadline == (epoch + seconds if seconds else 0), key
            assert tile["phase"] == ("RATE" if seconds else "DONE"), key
            assert format_agent_phase_label(tile, now=now) == {
                0: "DONE", 60: "-1:00", 90: "-1:30"}[seconds], key

    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions": dict(enumerate(rows))}))
    panes["acc-opencode-peer"] += "\n\n┃\n┃  continue\n┃\n┃  Build auto · Free\n"
    panes["acc-opencode-compact"] = "Free usage limit reached."
    tmux = FakeTmux(tmp_path)
    for offset, expected in [(59, []), (60, ["acc-opencode-peer"]), (65, []),
                             (90, []), (95, ["acc-opencode-compact"])]:
        if offset == 90:
            tmux.show(dict(panes, **{"acc-opencode-compact": panes["acc-opencode-compact"]
                                     + "\n\n┃  private draft\n┃  Build auto · Free\n"}))
        else:
            tmux.show(panes)
        actions = tmux.check(epoch + offset)
        assert [action["tmux_name"] for action in actions if action["sent"]] == expected, offset
    assert [keys[-1] for keys in tmux.sent()] == ["Enter", "Escape", "continue", "Enter"]
    print(None)


def test_free_limit_lifecycle(native, monkeypatch):
    """Clear old errors on resumed work and avoid promising unavailable attempts.
    Parameters: native - isolated session; monkeypatch - watcher setting.
    Returns: None.
    """
    print(f"native={object.__repr__(native)} monkeypatch={monkeypatch}")
    db, reg = native
    db.execute("CREATE TABLE session_message(session_id TEXT, time_created INTEGER, type TEXT, data TEXT)")
    db.execute("UPDATE session_v2 SET time_idle=?", (BUSY + 1000,))
    db.execute("INSERT INTO session_message VALUES ('ses_main', ?, 'idle', ?)",
               (BUSY + 1000, '{"error":{"type":"provider.free-limit","retryAfterMs":60000}}'))
    db.commit()
    activity = {}
    monkeypatch.setenv("ACC_OPENCODE_FREE_AUTOCONTINUE", "0")
    disabled = sample(reg, 2, "", activity)
    assert disabled.phase == "RATE" and disabled.queued_reset_at is None
    monkeypatch.delenv("ACC_OPENCODE_FREE_AUTOCONTINUE")
    assert sample(reg, 3, "", activity).queued_reset_at == START + timedelta(seconds=61)
    db.execute("UPDATE session_v2 SET time_busy=?", (BUSY + 4000,))
    db.commit()
    running = sample(reg, 5, "esc interrupt", activity)
    assert running.phase == "RUNNING" and not running.provider_exhausted and not running.queued_reset_at
    db.execute("UPDATE session_v2 SET time_idle=?", (BUSY + 6000,))
    db.execute("INSERT INTO session_message VALUES ('ses_main', ?, 'idle', '{}')", (BUSY + 6000,))
    db.commit()
    done = sample(reg, 7, "Free limit reached", activity)
    assert done.phase == "DONE" and not done.provider_exhausted and not done.queued_reset_at
    print(None)


@pytest.mark.parametrize("restored", [True, False])
def test_restored_native_turn_completion_speech(native, tmp_path, monkeypatch, restored):
    """Alternate status polls and idle tracker writes across restore and fresh work.
    Parameters: native - isolated OpenCode database and launch; tmp_path - tracker state;
        monkeypatch - isolate external effects; restored - begin with a preboot turn.
    Returns: None.
    """
    print(f"native=<fixture> tmp_path={tmp_path} monkeypatch={monkeypatch} restored={restored}")
    import time
    from types import SimpleNamespace
    import agent_status_publisher as publisher

    db, reg = native
    reg["launch_env"]["ACC_FEATURE_KEY"] = "resume"
    state = {"agents": {"run": {"token": "run", "kind": "opencode",
                                 "feature_key": "resume", "active_turn": False}}}
    calls = []
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher.shutil, "which", lambda _: "/mock/agent-tts")
    monkeypatch.setattr(publisher, "subprocess", SimpleNamespace(
        Popen=lambda argv, **kwargs: calls.append(argv), DEVNULL=publisher.subprocess.DEVNULL,
    ))
    now = int(time.time() * 1000)
    old = now - int(time.clock_gettime(time.CLOCK_BOOTTIME) * 1000) - 60000
    history = [(old, None, 0), (old, None, 0), (old, old + 1, 0)] if restored else []
    for start, end, expected in history + [
        (now - 100, None, 0), (now - 100, None, 0),
        (now - 100, now, 1), (now - 100, now, 1),
    ]:
        db.execute("UPDATE session_v2 SET time_busy=?, time_idle=? WHERE id='ses_main'", (start, end))
        db.commit()
        snapshot = publisher.publish_agent_status_tick(
            state, [reg], capture_pane=lambda _: "", tmux_has_session=lambda _: True,
            state_dir=tmp_path, activity_state={}, rate_limit_status={}, harness_rates=[],
            apply_outlines=False, persist_effort=False,
        )
        row = snapshot["by_tmux"][reg["tmux_name"]]
        assert row["run_token"] == "run"
        if end is None:
            assert row["phase_reason"] == "opencode-native-turn"
        hook = publisher.hook_running_snapshot(state, state_dir=tmp_path)
        publisher.announce_finished_transition(state, hook, tmp_path)
        assert len(calls) == expected, (start, end, calls)
    assert "All agents finished." in calls[0]
    print(None)
