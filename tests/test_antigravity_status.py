"""Exercise the status stream's public ACC reporting consumers."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_runtime_history import collect_runtime_spans
from acc_token_usage import scan_token_increments


def test_antigravity_status_usage_and_agent_time(tmp_path):
    """Count cumulative deltas and exclude time awaiting a human review.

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
    tokens = scan_token_increments(tmp_path, state_dir=state)
    assert [(row.harness, row.project, row.tokens) for row in tokens] == [
        ("antigravity", "/repo", 12), ("antigravity", "/repo", 20),
    ]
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    monkeypatch.setenv("CODEX_AGENT_RUN_ID", "test-token")
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$HOME/events"\n')
    tracker.chmod(0o700)
    conversation = str(uuid4())
    bridge = Path(__file__).resolve().parents[1] / "scripts/antigravity_status.py"
    for state, total in (("idle", 0), ("working", 0), ("tool_use", 10), ("idle", 20), ("idle", 20)):
        payload = {
            "conversation_id": conversation, "agent_state": state, "cwd": "/repo",
            "context_window": {"total_input_tokens": total, "total_output_tokens": 0},
            "email": "private@example.test", "conversation_title": "private prompt",
        }
        subprocess.run([sys.executable, str(bridge)], input=json.dumps(payload), text=True, check=True)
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "test-token")
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$HOME/events"\n')
    tracker.chmod(0o700)
    bridge = Path(__file__).resolve().parents[1] / "scripts/antigravity_status.py"
    conversation = str(uuid4())
    for event in ("PreInvocation", "PreInvocation", "Stop"):
        payload = {"conversationId": conversation, "cwd": "/repo"}
        payload.update(hookEventName=event, fullyIdle=True)
        result = subprocess.run([sys.executable, str(bridge), "--hook"], input=json.dumps(payload),
                                text=True, capture_output=True, check=True)
        assert json.loads(result.stdout) == {}
    assert (tmp_path / "events").read_text().splitlines() == ["turn-start", "turn-complete"]
    assert list(collect_runtime_spans(tmp_path, tmp_path / "tracker"))
    print(None)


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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(root))
    monkeypatch.setattr(publisher, "announce_vibe_question", lambda *args: None)
    monkeypatch.setattr(afk, "provider_icon", lambda *args: None)
    monkeypatch.setattr(afk.tkfont, "Font", lambda **kwargs: MagicMock(measure=lambda text: len(text) * 7))
    now = datetime.now(timezone.utc)
    conversation = str(uuid4())
    bridge = Path(__file__).resolve().parents[1] / "scripts/antigravity_status.py"
    state = {"agents": {}}
    registry = []
    for name in ("active", "neighbor"):
        token = f"antigravity-{name}"
        state["agents"][token] = {
            "token": token, "kind": "antigravity", "feature_key": name, "active_turn": False,
        }
        registry.append({
            "tmux_name": f"acc-antigravity-{name}", "kind": "antigravity", "project_path": "/repo",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": name},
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
        subprocess.run([sys.executable, str(bridge), *arguments], input=json.dumps(payload),
                       text=True, capture_output=True, check=True)
        snapshot = publisher.publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=index * 30), state_dir=root,
            capture_pane=lambda _: "", tmux_has_session=lambda _: True, apply_outlines=False,
            activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"]["acc-antigravity-active"]
        assert row["phase"] == phase, (hook, native_state, row)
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(root))
    monkeypatch.setenv("ACC_ANTIGRAVITY_SESSION_ID", "own")
    monkeypatch.setenv("ACC_ANTIGRAVITY_RUN_ID", "antigravity-test")
    for session in ("own", "other"):
        record_session(
            kind="antigravity", project_path=str(tmp_path), project_name="fixture", summary=session,
            tmux_name=f"acc-antigravity-{session}", session_id=session, root=root,
        )
    saved_id = str(uuid4())
    bridge = Path(__file__).resolve().parents[1] / "scripts/antigravity_status.py"
    for conversation in (saved_id, str(uuid4())):
        payload = {"hookEventName": "PreInvocation", "conversationId": conversation, "cwd": str(tmp_path)}
        result = subprocess.run([sys.executable, str(bridge), "--hook"], input=json.dumps(payload),
                                text=True, capture_output=True, check=True)
        assert json.loads(result.stdout) == {}
        assert get_session("own", root=root)["runtime_session_id"] == saved_id
        assert get_session("other", root=root)["runtime_session_id"] == ""
    print(None)
