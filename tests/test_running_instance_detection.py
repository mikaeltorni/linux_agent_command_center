"""Public lifecycle regressions for quota polling hiding live ACC instances."""

import importlib.util
import json
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from agent_status_publisher import build_agent_status_entries, build_status_snapshot


@pytest.fixture
def native_session(monkeypatch, tmp_path):
    """Create an isolated exact-conversation watcher and quota document.

    Parameters: monkeypatch - dependency overrides; tmp_path - fresh test directory.
    Returns: tracker module, state, registry, rollout, account quota, reference clock.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    loader = SourceFileLoader("running_instance_tracker", str(
        Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    ))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    moment = datetime(2026, 10, 7, 19, 12, tzinfo=timezone.utc)
    home = tmp_path / ".codex-account-2"
    path = home / "sessions/rollout-01a11752-9a8d-7c40-aae4-64125d3ede53.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "timestamp": "2026-10-07T18:57:20.234Z", "type": "event_msg",
        "payload": {"type": "task_started", "turn_id": "native-turn"},
    }) + "\n")
    agent = {
        "token": "terminal-closures", "kind": "codex", "feature_key": "feature",
        "codex_home": str(home), "codex_instance": "2", "cwd": "/repo",
        "started_at": "2026-10-07T18:57:16.904267+00:00",
        "active_started_at": "2026-10-07T18:57:20.234000+00:00",
        "active_turn": True, "active_turn_id": "native-turn",
    }
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-closures",
        "runtime_session_id": "01a11752-9a8d-7c40-aae4-64125d3ede53",
        "launch_env": {"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": "feature",
                       "ACC_CODEX_INSTANCE": "2"},
    }]
    state = {
        "agents": {"terminal-closures": agent}, "session_watch_initialized": True,
        "session_offsets": {str(path): path.stat().st_size},
        "session_context": {str(path): {
            "session_id": registry[0]["runtime_session_id"], "cwd": "/repo",
            "turn_id": "native-turn", "task_started_at": "2026-10-07T18:57:20.234Z",
            "lifecycle_agent_token": "terminal-closures", "lifecycle_binding_version": 2,
        }},
        "session_agent_tokens": {str(path): "terminal-closures"},
    }
    quota = {"clis": {"codex": {"enabled": True, "instances": [{
        "id": 2, "windows": [{"label": "week", "used_percent": 100.0,
                                "resets_at": moment.timestamp() + 3600}],
    }]}}}
    monkeypatch.setattr(tracker, "list_sessions", lambda: registry)
    monkeypatch.setattr(tracker, "list_session_files", lambda: [path])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda _: None)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda _: pytest.fail("replayed speech"))
    result = tracker, state, registry, path, quota, moment
    print(result)
    return result


def published_row(state, registry, moment, pane, quota, activity):
    """Observe lifecycle only through the public status snapshot builder.

    Parameters: state - tracker data; registry - session rows; moment - clock;
        pane - terminal capture; quota - account status; activity - tick memory.
    Returns: serialized lifecycle row for the terminal-closures conversation.
    """
    print(f"state={state} registry={registry} moment={moment} pane={pane} quota={quota} activity={activity}")
    entries = build_agent_status_entries(
        state, registry, now=moment, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=quota, activity_state=activity,
    )
    result = build_status_snapshot(entries, now=moment)["entries"][0]
    print(result)
    return result


@pytest.mark.parametrize("end_type", [None, "task_complete", "turn_aborted"])
def test_recovers_quota_cleared_native_turn(native_session, end_type):
    """Recover the lost live turn while respecting authoritative native ends.

    Parameters: native_session - fresh conversation fixture; end_type - optional native end.
    Returns: None.
    """
    print(f"native_session={native_session} end_type={end_type}")
    tracker, state, registry, path, quota, moment = native_session
    agent = state["agents"]["terminal-closures"]
    agent.update(active_turn=False, active_turn_id="",
                 active_completed_at="2026-10-07T19:04:20.980371+00:00")
    sibling = {"token": "sibling", "kind": "codex", "feature_key": "other",
               "cwd": "/repo", "active_turn": True, "active_turn_id": "sibling-turn"}
    state["agents"]["sibling"] = sibling
    if end_type:
        with path.open("a") as stream:
            stream.write(json.dumps({"timestamp": "2026-10-07T19:10:00Z",
                                     "type": "event_msg", "payload": {
                                         "type": end_type, "turn_id": "native-turn",
                                     }}) + "\n")
        state["session_offsets"][str(path)] = path.stat().st_size
    tracker.watch_session_logs_once(state)
    pane = "• Working (4m 43s • esc to interrupt)\n› Ask Codex to do anything\n" if end_type is None else "› Ask Codex to do anything\n"
    row = published_row(state, registry, moment, pane, {}, {})
    assert row["phase"] == ("RUNNING" if end_type is None else "DONE")
    assert row["run_active"] is (end_type is None)
    if end_type is None:
        assert row["task_started_at"] == "2026-10-07T18:57:20.234000+00:00"
    assert sibling == {"token": "sibling", "kind": "codex", "feature_key": "other",
                       "cwd": "/repo", "active_turn": True, "active_turn_id": "sibling-turn"}
    tracker.watch_session_logs_once(state)
    assert published_row(state, registry, moment, pane, {}, {})["phase"] == row["phase"]
    print(None)


@pytest.mark.parametrize("waiting", [False, True])
def test_native_turn_survives_account_quota(native_session, waiting):
    """Quota waits preserve a native turn so continued work remains observable.

    Parameters: native_session - fresh conversation fixture; waiting - visible auto-continue wait.
    Returns: None.
    """
    print(f"native_session={native_session} waiting={waiting}")
    tracker, state, registry, path, quota, moment = native_session
    assert tracker.stop_rate_limited_turns(state, status=quota, at=moment.timestamp()) == 0
    activity = {}
    pane = ("Personal usage limit reached (Auto-continue is enabled)\nResuming in 20m\n› \n"
            if waiting else "• Working (4m 43s • esc to interrupt)\n› \n")
    row = published_row(state, registry, moment, pane, quota, activity)
    assert row["phase"] == ("RATE" if waiting else "RUNNING")
    assert row["run_active"] is (not waiting)
    assert state["agents"]["terminal-closures"]["active_turn_id"] == "native-turn"
    row = published_row(state, registry, moment,
                        "• Working (5m 1s • esc to interrupt)\n› \n", quota, activity)
    assert row["phase"] == "RUNNING"
    assert row["run_active"] is True
    assert row["task_started_at"] == "2026-10-07T18:57:20.234000+00:00"
    print(None)
