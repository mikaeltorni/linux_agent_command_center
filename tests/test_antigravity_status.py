"""Exercise the status stream's public ACC reporting consumers."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import sqlite3

from acc_runtime_history import collect_runtime_spans
from usage_scan import calendar_day, collect_usage
from rust_tools import tool_path


def _field(number, value):
    """Encode one protobuf field as varint or length-delimited bytes.

    Parameters: number - field number; value - int for varint, bytes for a nested message.
    Returns: the encoded field bytes.
    """
    print(f"number={number} value={value!r}")

    def varint(amount):
        """Encode an unsigned varint.

        Parameters: amount - non-negative integer.
        Returns: varint bytes.
        """
        print(f"amount={amount}")
        out = bytearray()
        while True:
            low, amount = amount & 0x7F, amount >> 7
            out.append(low | (0x80 if amount else 0))
            if not amount:
                print(bytes(out))
                return bytes(out)

    if isinstance(value, int):
        result = varint(number << 3) + varint(value)
    else:
        result = varint(number << 3 | 2) + varint(len(value)) + value
    print(result)
    return result


def _conversation_db(path, workspace, calls):
    """Write a native Antigravity conversation store with per-call usage steps.

    Parameters: path - database path; workspace - workspace directory;
        calls - (completed epoch, uncached input, output, cache read) tuples.
    Returns: None.
    """
    print(f"path={path} workspace={workspace} calls={calls}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE steps (idx integer PRIMARY KEY, step_type integer, metadata blob)")
        database.execute("CREATE TABLE trajectory_metadata_blob (id text PRIMARY KEY, data blob)")
        uri = f"file://{workspace}".encode()
        database.execute("INSERT INTO trajectory_metadata_blob VALUES ('main', ?)",
                         (_field(1, _field(1, uri)),))
        database.execute("INSERT INTO steps VALUES (0, 14, ?)", (_field(1, _field(1, calls[0][0] - 5)),))
        for index, (at, uncached, output, cached) in enumerate(calls, start=1):
            usage = _field(1, 1401) + _field(2, uncached) + _field(3, output) + _field(10, output)
            if cached:
                usage += _field(5, cached)
            metadata = _field(1, _field(1, at - 3)) + _field(8, _field(1, at) + _field(2, 5)) + _field(9, usage)
            database.execute("INSERT INTO steps VALUES (?, 15, ?)", (index, metadata))
    print(None)


def test_antigravity_tokens_count_every_model_call_from_native_store(tmp_path):
    """Sum per-call processed usage instead of the context-window size.

    Parameters: tmp_path - isolated home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state = tmp_path / "tracker"
    stream = state / "antigravity" / "11111111-1111-4111-8111-111111111111.jsonl"
    stream.parent.mkdir(parents=True)
    stream.write_text("".join(json.dumps(row) + "\n" for row in [
        {"at": 1_800_000_000, "state": "working", "total": 32_000, "cwd": "/repo"},
        {"at": 1_800_000_010, "state": "idle", "total": 33_000, "cwd": "/repo"},
    ]))
    conversations = tmp_path / ".gemini/antigravity-cli/conversations"
    _conversation_db(conversations / "11111111-1111-4111-8111-111111111111.db", "/repo", [
        (1_800_000_005, 24_000, 300, 8_000), (1_800_000_010, 700, 200, 32_100),
    ])
    _conversation_db(conversations / "22222222-2222-4222-8222-222222222222.db", "/other", [
        (1_800_000_020, 5_000, 100, 0),
    ])
    snapshot = collect_usage(tmp_path, state_dir=state, now=1_800_000_020)
    assert snapshot.daily == {calendar_day(1_800_000_000): 70_400}
    assert {path: sum(days.values()) for path, days in snapshot.by_project.items()} == {"/repo": 65_300, "/other": 5_100}
    assert snapshot.rates["antigravity"]["tokens_per_minute"] == 600
    print(None)


def test_retained_status_stream_usage_is_replaced_by_native_store(tmp_path):
    """Drop daily totals retained from the old status-stream source.

    Parameters: tmp_path - isolated home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state = tmp_path / "tracker"
    stream = state / "antigravity" / "11111111-1111-4111-8111-111111111111.jsonl"
    stream.parent.mkdir(parents=True)
    day = calendar_day(1_800_000_000)
    (state / "token_usage_sources.json").write_text(json.dumps({
        str(stream.resolve()): {"/repo": {day: 1_000}},
    }))
    stream.write_text(json.dumps({"at": 1_800_000_000, "state": "idle", "total": 1_000, "cwd": "/repo"}) + "\n")
    _conversation_db(tmp_path / ".gemini/antigravity-cli/conversations/11111111-1111-4111-8111-111111111111.db",
                     "/repo", [(1_800_000_005, 24_000, 300, 8_000)])
    snapshot = collect_usage(tmp_path, state_dir=state)
    assert snapshot.daily == {day: 32_300}
    print(None)


def test_antigravity_status_agent_time(tmp_path):
    """Exclude time awaiting a human review from Antigravity agent time.

    Parameters: tmp_path - isolated tracker state and home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state = tmp_path / "tracker"
    path = state / "antigravity" / "session.jsonl"
    path.parent.mkdir(parents=True)
    records = [
        {"at": 100, "state": "working", "total": 0, "cwd": "/repo"},
        {"at": 103, "state": "reviewing", "total": 12, "cwd": "/repo"},
        {"at": 130, "state": "tool_use", "total": 12, "cwd": "/repo"},
        {"at": 140, "state": "idle", "total": 32, "cwd": "/repo"},
        {"at": 145, "state": "idle", "total": 32, "cwd": "/repo"},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in records))
    spans = list(collect_runtime_spans(tmp_path, state))
    assert [(kind, start, end) for kind, (_, start, end) in spans] == [
        ("antigravity", 100, 103), ("antigravity", 130, 140),
    ]
    print(None)


def test_status_bridge_emits_lifecycle_and_drops_account_fields(tmp_path, monkeypatch):
    """Send native status updates through the status command using a fake tracker.

    Parameters: tmp_path - isolated home and tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import subprocess
    from uuid import uuid4

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    monkeypatch.setenv("ACC_RUN_ID", "test-token")
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$HOME/events"\n')
    tracker.chmod(0o700)
    conversation = str(uuid4())
    bridge = tool_path("acc-antigravity-hook")
    for state, total in (("idle", 0), ("working", 0), ("tool_use", 10), ("idle", 20), ("idle", 20)):
        payload = {
            "conversation_id": conversation, "agent_state": state, "cwd": "/repo",
            "context_window": {"total_input_tokens": total, "total_output_tokens": 0},
            "email": "private@example.test", "conversation_title": "private prompt",
        }
        subprocess.run([str(bridge)], input=json.dumps(payload), text=True, check=True)
    assert (tmp_path / "events").read_text().splitlines() == ["turn-start", "turn-complete"]
    samples = (tmp_path / "tracker/antigravity" / f"{conversation}.jsonl").read_text()
    assert len(samples.splitlines()) == 4
    assert "private" not in samples
    print(None)


def test_native_hooks_track_turn_when_status_is_initializing(tmp_path, monkeypatch):
    """Use native lifecycle events when the TUI reports a stale startup state.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import subprocess
    from uuid import uuid4

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "test-token")
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$HOME/events"\n')
    tracker.chmod(0o700)
    bridge = tool_path("acc-antigravity-hook")
    conversation = str(uuid4())
    for event in ("PreInvocation", "PreInvocation", "Stop"):
        payload = {"conversationId": conversation, "cwd": "/repo"}
        payload.update(hookEventName=event, fullyIdle=True)
        result = subprocess.run([str(bridge), "--hook"], input=json.dumps(payload),
                                text=True, capture_output=True, check=True)
        assert json.loads(result.stdout) == {}
    assert (tmp_path / "events").read_text().splitlines() == ["turn-start", "turn-complete"]
    assert list(collect_runtime_spans(tmp_path, tmp_path / "tracker"))
    print(None)


def _wait_for_total(journal, total):
    """Wait for a detached refresh to publish the expected token count.

    Parameters: journal - conversation journal path; total - expected token count.
    Returns: None.
    """
    print(f"journal={journal} total={total}")
    import fcntl
    import time

    for _ in range(200):
        # The writer flushes the journal before replacing the launch sample.
        # Wait for both publications under the same lock as the bridge.
        with journal.open() as stream:
            fcntl.flock(stream, fcntl.LOCK_SH)
            latest = json.loads(stream.readlines()[-1])
        if latest["total"] == total:
            print(None)
            return
        time.sleep(0.01)
    raise AssertionError(f"Missing refresh for {total} tokens")


def test_native_antigravity_lifecycle_reaches_working_and_question_cards(tmp_path, monkeypatch):
    """Render native turns even when the asynchronous tracker hook misses a transition.

    Parameters: tmp_path - isolated tracker state and home; monkeypatch - environment and publisher patches.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from datetime import datetime, timedelta, timezone
    import subprocess
    from unittest.mock import MagicMock
    from uuid import uuid4

    import acc_afk_indicator as afk
    import agent_status_publisher as publisher

    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "tracker"
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(root))
    monkeypatch.setattr(publisher, "announce_terminal_question", lambda *args: None)
    monkeypatch.setattr(afk, "provider_icon", lambda *args: None)
    monkeypatch.setattr(afk.tkfont, "Font", lambda **kwargs: MagicMock(measure=lambda text: len(text) * 7))
    now = datetime.now(timezone.utc)
    conversation = str(uuid4())
    bridge = tool_path("acc-antigravity-hook")
    state = {"agents": {}}
    registry = []
    for name in ("active", "neighbor"):
        token = f"antigravity-{name}"
        state["agents"][token] = {
            "token": token, "kind": "antigravity", "feature_key": name, "active_turn": False,
        }
        registry.append({
            "tmux_name": f"acc-antigravity-{name}", "kind": "antigravity", "project_path": "/repo",
            "launch_env": {"ACC_FEATURE_KEY": name},
        })
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "antigravity-active")
    activity = {}
    canvas = MagicMock()
    states = (
        ("PreInvocation", None, "RUNNING"),
        (None, "tool_use", "RUNNING"),
        (None, "reviewing", "ATTN"),
        (None, "working", "RUNNING"),
        ("Stop", None, "DONE"),
    )
    for index, (hook, native_state, phase) in enumerate(states):
        if hook:
            arguments = ["--hook"]
            payload = {"hookEventName": hook, "conversationId": conversation, "cwd": "/repo"}
        else:
            arguments = []
            payload = {"conversation_id": conversation, "agent_state": native_state, "cwd": "/repo"}
            payload["context_window"] = dict(total_input_tokens=index, total_output_tokens=0)
        subprocess.run([str(bridge), *arguments], input=json.dumps(payload),
                       text=True, capture_output=True, check=True)
        if not hook:
            _wait_for_total(root / "antigravity" / f"{conversation}.jsonl", index)
        snapshot = publisher.publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=index * 30), state_dir=root,
            capture_pane=lambda _: "", tmux_has_session=lambda _: True, apply_outlines=False,
            activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"]["acc-antigravity-active"]
        assert row["phase"] == phase, (hook, native_state, row)
        if native_state in ("working", "tool_use"):
            view = publisher.hook_running_snapshot(state, state_dir=root)
            active = next(item for item in view["entries"] if item["run_token"] == "antigravity-active")
            assert active["phase"] == "RUNNING"
        assert snapshot["by_tmux"]["acc-antigravity-neighbor"]["phase"] == "DONE"
        cards = afk.draw_dashboard(canvas, snapshot, (1920, 1080))
        assert [card[4]["tmux_name"] for card in cards] == (
            ["acc-antigravity-active"] if phase != "DONE" else []
        )
        if phase == "ATTN":
            assert row["phase_reason"] == "awaiting-user-answer"
    print(None)


def test_native_antigravity_callback_binds_exact_acc_bookmark(tmp_path, monkeypatch):
    """Bind the native conversation to the wrapped launch with the same ACC identity.

    Parameters: tmp_path - isolated tracker root and home; monkeypatch - environment patches for the native callback.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import subprocess
    from uuid import uuid4

    from tracker_sessions import get_session, record_session

    root = tmp_path / "tracker"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(root))
    monkeypatch.setenv("ACC_ANTIGRAVITY_SESSION_ID", "own")
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "antigravity-test")
    for session in ("own", "other"):
        record_session(
            kind="antigravity", project_path=str(tmp_path), project_name="fixture", summary=session,
            tmux_name=f"acc-antigravity-{session}", session_id=session, root=root,
        )
    saved_id = str(uuid4())
    bridge = tool_path("acc-antigravity-hook")
    for conversation in (saved_id, str(uuid4())):
        payload = {"hookEventName": "PreInvocation", "conversationId": conversation, "cwd": str(tmp_path)}
        result = subprocess.run([str(bridge), "--hook"], input=json.dumps(payload),
                                text=True, capture_output=True, check=True)
        assert json.loads(result.stdout) == {}
        assert get_session("own", root=root)["runtime_session_id"] == saved_id
        assert get_session("other", root=root)["runtime_session_id"] == ""
    print(None)


def test_taskbar_age_after_antigravity_turn_between_polls(tmp_path, monkeypatch):
    """Keep the exact finish on the taskbar even when ACC missed the entire turn.

    Parameters: tmp_path - isolated tracker home, monkeypatch - launch environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from datetime import datetime, timedelta, timezone
    import subprocess
    from uuid import uuid4

    from agent_status_publisher import publish_agent_status_tick

    root = tmp_path / "tracker"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(root))
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "ag")
    bridge = tool_path("acc-antigravity-hook")
    conversation = str(uuid4())
    for event in ("PreInvocation", "Stop"):
        payload = {"hookEventName": event, "conversationId": conversation, "cwd": "/repo"}
        subprocess.run([str(bridge), "--hook"], input=json.dumps(payload),
                       text=True, capture_output=True, check=True)
    journal = root / "antigravity" / f"{conversation}.jsonl"
    stop = datetime.fromtimestamp(json.loads(journal.read_text().splitlines()[-1])["at"], timezone.utc)
    payload = {"conversation_id": conversation, "agent_state": "idle", "cwd": "/repo",
               "context_window": {"total_input_tokens": 10, "total_output_tokens": 2}}
    subprocess.run([str(bridge)], input=json.dumps(payload),
                   text=True, capture_output=True, check=True)
    _wait_for_total(journal, 12)
    agents = {}
    registry = []
    for key, kind in (("ag", "antigravity"), ("other", "antigravity"), ("cx", "codex")):
        agents[key] = {"kind": kind, "token": key, "feature_key": key, "active_turn": False}
        registry.append({"id": key, "kind": kind, "tmux_name": f"acc-{key}", "project_path": "/repo",
                         "launch_env": {"ACC_FEATURE_KEY": key}})
    agents["cx"]["active_completed_at"] = stop.isoformat()
    hint = "Accept-edits mode: file edits auto-approved (shift+tab to cycle)"
    for minutes, body, phase in ((15, hint, "DONE"), (16, "real draft", "DRAFT")):
        pane = f"────────────────────\n> {body}\n────────────────────\n? for shortcuts"
        publish_agent_status_tick(
            {"agents": agents}, registry, now=stop + timedelta(minutes=minutes), state_dir=root,
            capture_pane=lambda name: pane if name == "acc-ag" else "",
            tmux_has_session=lambda _: True, apply_outlines=False, activity_state={}, rate_limit_status={},
        )
        bar = json.loads((root / "model_status_bar.json").read_text())
        rows = {row["session_id"]: row for provider in bar["providers"] for row in provider["agents"]}
        assert rows["cx"]["ready_completed_at"] == stop.isoformat()
        assert not rows["other"]["last_worked_at"]
        assert rows["ag"]["last_worked_at"] == stop.isoformat()
        assert rows["ag"]["phase"] == phase
        assert rows["ag"]["ready_completed_at"] == (stop.isoformat() if phase == "DONE" else "")
    print(None)


def test_stop_announces_once_after_tracker_contention(tmp_path):
    """Deliver a native finish even when another tracker transaction holds the lock.

    Parameters: tmp_path - isolated tracker home and speech capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import fcntl
    import os
    import subprocess
    import threading
    import time
    from uuid import uuid4

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    binaries = tmp_path / ".local/bin"
    binaries.mkdir(parents=True)
    (binaries / "codex-agent-tracker").symlink_to(scripts / "codex-agent-tracker")
    engine = binaries / "agent-tts"
    engine.write_text('#!/bin/sh\necho "$@" >> "$HOME/speech"\n')
    engine.chmod(0o700)
    env = dict(HOME=str(tmp_path), PATH=os.defpath, ACC_ANTIGRAVITY_RUN_ID="native",
               ACC_TRACKER_STATE_DIR=str(tmp_path), ACC_LOG_DIR=str(tmp_path))
    state = tmp_path / "state.json"
    agent = dict(token="native", kind="antigravity", voice="af_alloy", label="Google Antigravity",
                 project_name="Widget", active_turn=False)
    state.write_text(json.dumps({"boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                                 "agents": {"native": agent}}))
    conversation = str(uuid4())
    with (tmp_path / "state.lock").open("a") as lock:
        for index, event in enumerate(("PreInvocation", "Stop", "Stop")):
            if index == 1:
                fcntl.flock(lock, fcntl.LOCK_EX)
                release = threading.Timer(3.5, fcntl.flock, (lock, fcntl.LOCK_UN))
                release.start()
            payload = dict(hookEventName=event, conversationId=conversation, cwd=str(tmp_path))
            result = subprocess.run([tool_path("acc-antigravity-hook"), "--hook"],
                                    env=env, input=json.dumps(payload), text=True, capture_output=True,
                                    check=True, timeout=12)
            assert result.stdout.strip() == "{}"
            if index == 0:
                assert json.loads(state.read_text())["agents"]["native"]["active_turn"]
            if index == 1:
                release.join()
    speech = tmp_path / "speech"
    for _ in range(100):
        if speech.exists() and "--event finish" in speech.read_text():
            break
        time.sleep(0.02)
    assert not json.loads(state.read_text())["agents"]["native"]["active_turn"]
    calls = speech.read_text().splitlines()
    assert sum("--event start" in call for call in calls) == 1
    finishes = [call for call in calls if "--event finish" in call]
    assert len(finishes) == 1 and "--voice af_alloy" in finishes[0]
    print(None)


def test_statusline_returns_while_journal_locked(tmp_path):
    """Keep the native statusline responsive while a previous callback holds the journal.

    Parameters: tmp_path - isolated tracker root and home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import fcntl
    import os
    import subprocess
    from uuid import uuid4

    bridge = tool_path("acc-antigravity-hook")
    env = dict(HOME=str(tmp_path), PATH=os.defpath, ACC_ANTIGRAVITY_RUN_ID="native",
               ACC_TRACKER_STATE_DIR=str(tmp_path))
    conversation = str(uuid4())
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.symlink_to("/bin/true")
    start = dict(hookEventName="PreInvocation", conversationId=conversation, cwd="/repo")
    subprocess.run([bridge, "--hook"], env=env, input=json.dumps(start), text=True, check=True)
    journal = tmp_path / "antigravity" / f"{conversation}.jsonl"
    payload = dict(conversation_id=conversation, agent_state="working", cwd="/repo",
                   context_window=dict(total_input_tokens=30900, total_output_tokens=6))
    with journal.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        result = subprocess.run([bridge], env=env, input=json.dumps(payload), text=True,
                                capture_output=True, check=True, timeout=0.25)
        assert result.stdout == result.stderr == ""
    _wait_for_total(journal, 30906)
    first, refresh = map(json.loads, journal.read_text().splitlines())
    assert refresh["total"] == 30906
    assert refresh["state"] == "working"
    assert refresh["turn"] == first["turn"] != ""
    print(None)


def test_antigravity_footer_subagents_parses_last_nonblank_footer():
    """Parse active subagent counts only from the last nonblank native Antigravity footer.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from antigravity_status import antigravity_footer_subagents

    assert antigravity_footer_subagents("? for shortcuts  accept-edits · Gemini 4 Neon · medium · 2 subagent(s)\n") == 2
    assert antigravity_footer_subagents("accept-edits · Claude Opus 5.5 · 1 subagent(s)") == 1
    assert antigravity_footer_subagents("? for shortcuts  accept-edits · Gemini 4 Neon · 0 subagent(s)") == 0
    assert antigravity_footer_subagents("? for shortcuts  accept-edits · Gemini 4 Neon · medium") == 0
    assert antigravity_footer_subagents("? for shortcuts  accept-edits · Gemini 4 Neon · 3 subagent(s)\n> draft") == 0
    assert antigravity_footer_subagents("") == 0
    print(None)
